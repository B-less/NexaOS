//! Supervises llama-server: started on the first question, unloaded after
//! `idle` without requests, restarted if it dies. It listens only on a Unix
//! socket in a folder no one else can enter, and runs at lower CPU priority
//! than your apps (nice 5). It runs on the graphics card when there is one
//! (gpu.rs), and falls back to the CPU if loading on the GPU fails.

use crate::catalog::Model;
use crate::config::Config;
use crate::{cpu, gpu, http, models};
use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

#[derive(Clone, Copy, Debug, PartialEq, serde::Serialize)]
#[serde(rename_all = "lowercase")]
pub enum State {
    Idle,
    Loading,
    Ready,
}

struct Inner {
    child: Option<Child>,
    model: Option<&'static str>,
    state: State,
    last_used: Instant,
    /// The GPU devices the running model was loaded on (empty: the CPU).
    on: Vec<gpu::Device>,
}

pub struct Supervisor {
    cfg: Config,
    socket: PathBuf,
    log: &'static str,
    context: u32,
    /// Brief state access only (status must answer while a model loads).
    inner: Mutex<Inner>,
    /// Held while (re)starting the model server, so two requests never
    /// start two servers.
    load: Mutex<()>,
    active: AtomicUsize,
    pub threads: usize,
    pub threads_batch: usize,
}

/// Counts a request as in flight; the model is never unloaded under one.
pub struct InUse<'a>(&'a Supervisor);

impl Drop for InUse<'_> {
    fn drop(&mut self) {
        self.0.active.fetch_sub(1, Ordering::SeqCst);
        self.0.inner.lock().unwrap().last_used = Instant::now();
    }
}

impl Supervisor {
    /// The chat model's server.
    pub fn new(cfg: Config) -> Supervisor {
        let (socket, context) = (cfg.llm_socket(), cfg.context);
        Supervisor::with(cfg, socket, "llama-server.log", context)
    }

    /// The vision model's server: one screenshot and a short question fit
    /// in 4k tokens.
    pub fn vision(cfg: Config) -> Supervisor {
        let socket = cfg.vision_socket();
        Supervisor::with(cfg, socket, "llama-server-vision.log", 4096)
    }

    fn with(cfg: Config, socket: PathBuf, log: &'static str, context: u32) -> Supervisor {
        let threads = cpu::physical_cores(&cfg.sys_root).max(1);
        let threads_batch = cpu::logical_cpus(&cfg.sys_root).max(threads);
        Supervisor {
            socket,
            log,
            context,
            cfg,
            inner: Mutex::new(Inner { child: None, model: None, state: State::Idle, last_used: Instant::now(), on: Vec::new() }),
            load: Mutex::new(()),
            active: AtomicUsize::new(0),
            threads,
            threads_batch,
        }
    }

    pub fn status(&self) -> (State, Option<&'static str>) {
        let mut inner = self.inner.lock().unwrap();
        if let Some(child) = inner.child.as_mut() {
            if !matches!(child.try_wait(), Ok(None)) {
                inner.child = None;
                inner.state = State::Idle;
                inner.model = None;
            }
        }
        (inner.state, inner.model)
    }

    pub fn socket(&self) -> &std::path::Path {
        &self.socket
    }

    /// Names of the GPUs the loaded model runs on (empty: the CPU).
    pub fn running_on(&self) -> Vec<String> {
        self.inner.lock().unwrap().on.iter().map(|d| d.name.clone()).collect()
    }

    /// llama-server's arguments for `m` on the CPU only.
    #[cfg(test)]
    pub fn args(&self, m: &Model) -> Vec<String> {
        self.args_on(m, &[])
    }

    /// llama-server's arguments for `m` on `devices` (empty: the CPU only).
    pub fn args_on(&self, m: &Model, devices: &[gpu::Device]) -> Vec<String> {
        let s = |v: &str| v.to_string();
        let mut args = vec![
            s("--model"), models::path(&self.cfg, m).to_string_lossy().into(),
            s("--host"), self.socket.to_string_lossy().into(),
            s("--threads"), self.threads.to_string(),
            s("--threads-batch"), self.threads_batch.to_string(),
            s("--ctx-size"), self.context.to_string(),
            s("--parallel"), s("1"),
            s("--flash-attn"), s("auto"),
            s("--cache-type-k"), s("q8_0"),
            s("--cache-type-v"), s("q8_0"),
            s("--cache-reuse"), s("256"),
            s("--jinja"),
            s("--no-webui"),
        ];
        if let Some(p) = crate::catalog::projector(m) {
            args.extend([s("--mmproj"), self.cfg.models_dir().join(p.file).to_string_lossy().into()]);
        }
        if devices.is_empty() {
            // Explicitly the CPU: no surprise offload to whatever llama.cpp finds.
            args.extend([s("--device"), s("none"), s("--gpu-layers"), s("0")]);
        } else {
            // As many layers as fit (llama-server's --fit is on by default).
            let ids: Vec<&str> = devices.iter().map(|d| d.id.as_str()).collect();
            args.extend([s("--device"), ids.join(","), s("--gpu-layers"), s("auto")]);
            // The desktop draws with the same card, and gets it only between
            // two pieces of the model's work: smaller pieces (128 tokens of
            // a prompt, not 512) keep the mouse and windows moving while a
            // long prompt is read. And while the card works, the CPU threads
            // sleep instead of spinning (llama.cpp polls by default), so
            // they don't take the processor from the desktop either.
            args.extend([s("--ubatch-size"), s("128"), s("--poll"), s("0")]);
        }
        args
    }

    /// Make sure `m` is loaded and answering; returns a guard that keeps it
    /// loaded until dropped.
    pub fn acquire(&self, m: &'static Model) -> Result<InUse<'_>, String> {
        if !models::is_installed(&self.cfg, m) {
            return Err(format!("model '{}' is not installed", m.name));
        }
        self.active.fetch_add(1, Ordering::SeqCst);
        let guard = InUse(self);
        let _loading = self.load.lock().unwrap();
        let mut inner = self.inner.lock().unwrap();
        let alive = inner.child.as_mut().map_or(false, |c| matches!(c.try_wait(), Ok(None)));
        if alive && inner.model == Some(m.name) && inner.state == State::Ready {
            return Ok(guard);
        }
        if let Some(mut old) = inner.child.take() {
            old.kill().ok();
            old.wait().ok();
        }
        drop(inner);
        let devices = gpu::to_use(&self.cfg);
        match self.start(m, &devices) {
            Ok(()) => Ok(guard),
            Err(e) if !devices.is_empty() => {
                // The GPU didn't work out: remember that, and use the CPU.
                let names: Vec<&str> = devices.iter().map(|d| d.name.as_str()).collect();
                // The CPU run rewrites the log, so point at the saved copy.
                let e = e.replace(&format!("see {}", self.log), &format!("see {}.gpu-failed", self.log));
                let reason = format!("{}: {e}", names.join(", "));
                eprintln!("nexa-mindd: loading on the GPU failed ({reason}); using the CPU from now on");
                gpu::record_failure(&self.cfg, &reason);
                std::fs::copy(self.cfg.state_dir.join(self.log), self.cfg.state_dir.join(format!("{}.gpu-failed", self.log))).ok();
                self.start(m, &[]).map(|()| guard)
            }
            Err(e) => Err(e),
        }
    }

    /// Start llama-server for `m` on `devices` and wait until it answers.
    fn start(&self, m: &'static Model, devices: &[gpu::Device]) -> Result<(), String> {
        let mut inner = self.inner.lock().unwrap();
        if let Some(mut old) = inner.child.take() {
            old.kill().ok();
            old.wait().ok();
        }
        std::fs::create_dir_all(self.cfg.private_dir()).map_err(|e| e.to_string())?;
        std::fs::remove_file(&self.socket).ok();
        let log = std::fs::File::create(self.cfg.state_dir.join(self.log)).map_err(|e| e.to_string())?;
        let mut cmd = Command::new(&self.cfg.llama_server);
        cmd.args(self.args_on(m, devices)).stdin(Stdio::null()).stdout(log.try_clone().map_err(|e| e.to_string())?).stderr(log);
        // Mesa compiles the GPU's shaders once and keeps them here.
        cmd.env("MESA_SHADER_CACHE_DIR", self.cfg.state_dir.join("cache").join("mesa"));
        cmd.env("XDG_CACHE_HOME", self.cfg.state_dir.join("cache"));
        // SAFETY: setpriority is async-signal-safe; runs in the child before exec.
        unsafe {
            cmd.pre_exec(|| {
                libc::setpriority(libc::PRIO_PROCESS, 0, 5);
                Ok(())
            });
        }
        let child = cmd.spawn().map_err(|e| format!("can't start {}: {e}", self.cfg.llama_server.display()))?;
        inner.child = Some(child);
        inner.model = Some(m.name);
        inner.state = State::Loading;
        inner.on = devices.to_vec();
        drop(inner);
        // Wait for the model to load (llama-server answers /health with 200
        // once ready, 503 while loading). The state lock is free meanwhile.
        let started = Instant::now();
        loop {
            {
                let mut inner = self.inner.lock().unwrap();
                if let Some(c) = inner.child.as_mut() {
                    if let Ok(Some(status)) = c.try_wait() {
                        inner.child = None;
                        inner.state = State::Idle;
                        inner.model = None;
                        inner.on.clear();
                        return Err(format!("the model server stopped while loading ({status}); see {}", self.log));
                    }
                }
            }
            if let Ok(s) = http::send(&self.socket, "GET", "/health", b"") {
                if matches!(http::read_response(s), Ok((200, _))) {
                    break;
                }
            }
            if started.elapsed() > Duration::from_secs(300) {
                let mut inner = self.inner.lock().unwrap();
                if let Some(mut c) = inner.child.take() {
                    c.kill().ok();
                    c.wait().ok();
                }
                inner.state = State::Idle;
                inner.model = None;
                inner.on.clear();
                return Err("the model took too long to load".into());
            }
            std::thread::sleep(Duration::from_millis(250));
        }
        let mut inner = self.inner.lock().unwrap();
        inner.state = State::Ready;
        inner.last_used = Instant::now();
        Ok(())
    }

    pub fn unload(&self) {
        let mut inner = self.inner.lock().unwrap();
        if let Some(mut c) = inner.child.take() {
            c.kill().ok();
            c.wait().ok();
        }
        inner.state = State::Idle;
        inner.model = None;
        inner.on.clear();
    }

    /// Called periodically: unload once nothing has used the model for `idle`.
    pub fn reap_if_idle(&self) -> bool {
        let idle_long = {
            let inner = self.inner.lock().unwrap();
            inner.child.is_some() && self.active.load(Ordering::SeqCst) == 0 && inner.last_used.elapsed() >= self.cfg.idle
        };
        if idle_long {
            self.unload();
        }
        idle_long
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn arguments_keep_the_model_private_and_tuned() {
        let mut cfg = Config::from_env();
        cfg.run_dir = "/run/nexa-mind".into();
        let sup = Supervisor::new(cfg);
        let m = crate::catalog::find(crate::catalog::DEFAULT_CHAT).unwrap();
        let args = sup.args(m);
        let after = |flag: &str| args[args.iter().position(|a| a == flag).unwrap() + 1].clone();
        assert_eq!(after("--host"), "/run/nexa-mind/private/llm.sock", "Unix socket only, never a TCP port");
        assert_eq!(after("--threads"), sup.threads.to_string());
        assert!(sup.threads <= sup.threads_batch);
        assert!(args.contains(&"--jinja".to_string()), "tool calling needs the chat template");
        assert!(!args.contains(&"--mmproj".to_string()), "the chat model has no eyes");
        assert_eq!(after("--device"), "none", "without a GPU: explicitly the CPU");
        assert_eq!(after("--gpu-layers"), "0");
        let gpu = [gpu::Device { id: "Vulkan0".into(), name: "Intel(R) UHD Graphics 620".into(), memory_mb: 7865 },
                   gpu::Device { id: "Vulkan1".into(), name: "NVIDIA GeForce GTX 1650".into(), memory_mb: 4096 }];
        let on = sup.args_on(m, &gpu);
        let after = |flag: &str| on[on.iter().position(|a| a == flag).unwrap() + 1].clone();
        assert_eq!(after("--device"), "Vulkan0,Vulkan1");
        assert_eq!(after("--gpu-layers"), "auto", "as many layers as fit in the card's memory");
        assert_eq!(after("--ubatch-size"), "128", "short pieces of GPU work, so the desktop gets the card in between");
        assert_eq!(after("--poll"), "0", "CPU threads sleep while the card works");
        assert!(!args.contains(&"--poll".to_string()), "on the CPU, llama.cpp's own polling stays");
    }

    #[test]
    fn the_vision_model_runs_apart_with_its_projector() {
        let mut cfg = Config::from_env();
        cfg.run_dir = "/run/nexa-mind".into();
        cfg.state_dir = "/var/lib/nexa-mind".into();
        let sup = Supervisor::vision(cfg);
        let m = crate::catalog::find(crate::catalog::DEFAULT_GROUND).unwrap();
        let args = sup.args(m);
        let after = |flag: &str| args[args.iter().position(|a| a == flag).unwrap() + 1].clone();
        assert_eq!(after("--host"), "/run/nexa-mind/private/vision.sock");
        assert_eq!(after("--mmproj"), "/var/lib/nexa-mind/models/UGround-V1-2B.mmproj-fp16.gguf");
        assert_eq!(after("--ctx-size"), "4096");
    }

    #[test]
    fn refuses_a_model_that_isnt_installed() {
        let mut cfg = Config::from_env();
        cfg.state_dir = std::env::temp_dir().join(format!("nexa-sup-{}", std::process::id()));
        let sup = Supervisor::new(cfg);
        let m = crate::catalog::find(crate::catalog::DEFAULT_CHAT).unwrap();
        assert!(sup.acquire(m).err().unwrap().contains("not installed"));
        assert_eq!(sup.active.load(Ordering::SeqCst), 0, "a refused request doesn't stay counted");
    }
}
