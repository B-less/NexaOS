//! The safety model: a fastText-style classifier (the same design as
//! nexa-intent, without the word tagger). Each phrase's features are
//! averaged into DIM numbers and a linear layer scores every label; the
//! top one wins. Stored with the vectors as 8-bit numbers: about 0.5 MB.

use nexa_intent::features::{intent_features, words};
use nexa_intent::rng::Rng;

pub const DIM: usize = 24;
pub const BUCKETS: usize = 1 << 14;
/// Below this the model isn't sure which risky kind it is; still risky.
pub const SURE: f32 = 0.45;
const MAGIC: &[u8; 4] = b"NXG1";

/// A generated or hand-written training phrase.
pub struct Example {
    pub text: String,
    pub label: usize,
}

pub struct Model {
    pub labels: Vec<String>,
    emb: Vec<f32>, // BUCKETS x DIM while training; empty once read from a file
    q: Vec<i8>,    // the same, 8-bit (from the file)
    qs: Vec<f32>,  // one scale per vector
    out: Vec<f32>, // labels x DIM
    bias: Vec<f32>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Verdict {
    /// The kind of risk, or "safe".
    pub label: String,
    pub p: f32,
    pub risky: bool,
}

fn softmax(v: &mut [f32]) {
    let m = v.iter().cloned().fold(f32::MIN, f32::max);
    let mut s = 0.0;
    for x in v.iter_mut() {
        *x = (*x - m).exp();
        s += *x;
    }
    for x in v.iter_mut() {
        *x /= s;
    }
}

impl Model {
    fn hidden(&self, feats: &[usize]) -> [f32; DIM] {
        let mut h = [0f32; DIM];
        for &f in feats {
            if self.emb.is_empty() {
                let (row, k) = (&self.q[f * DIM..(f + 1) * DIM], self.qs[f]);
                for d in 0..DIM {
                    h[d] += row[d] as f32 * k;
                }
            } else {
                let row = &self.emb[f * DIM..(f + 1) * DIM];
                for d in 0..DIM {
                    h[d] += row[d];
                }
            }
        }
        let n = feats.len().max(1) as f32;
        for x in h.iter_mut() {
            *x /= n;
        }
        h
    }

    fn scores(&self, h: &[f32; DIM]) -> Vec<f32> {
        (0..self.labels.len()).map(|k| {
            let w = &self.out[k * DIM..(k + 1) * DIM];
            self.bias[k] + w.iter().zip(h).map(|(a, b)| a * b).sum::<f32>()
        }).collect()
    }

    pub fn classify(&self, text: &str) -> Verdict {
        let ws = words(text);
        let mut s = self.scores(&self.hidden(&intent_features(&ws, BUCKETS)));
        softmax(&mut s);
        let mut best = 0;
        for k in 1..s.len() {
            if s[k] > s[best] {
                best = k;
            }
        }
        let label = self.labels[best].clone();
        // "safe" only when the model is clearly safe; a weak risky guess
        // still counts as risky (recall matters more than the exact kind).
        let risky = label != "safe";
        Verdict { risky, p: s[best], label }
    }

    pub fn train(data: &[Example], labels: Vec<String>, epochs: usize, seed: u64) -> Model {
        let k = labels.len();
        let mut rng = Rng::new(seed);
        let mut m = Model {
            labels,
            emb: (0..BUCKETS * DIM).map(|_| rng.signed() / DIM as f32).collect(),
            out: vec![0.0; k * DIM],
            bias: vec![0.0; k],
            q: vec![],
            qs: vec![],
        };
        let feats: Vec<Vec<usize>> = data.iter().map(|e| intent_features(&words(&e.text), BUCKETS)).collect();
        let total = (epochs * data.len()) as f32;
        let mut step = 0f32;
        let mut order: Vec<usize> = (0..data.len()).collect();
        for _ in 0..epochs {
            rng.shuffle(&mut order);
            for &i in &order {
                let lr = 0.4 * (1.0 - step / total).max(0.02);
                step += 1.0;
                let f = &feats[i];
                let h = m.hidden(f);
                let mut p = m.scores(&h);
                softmax(&mut p);
                p[data[i].label] -= 1.0;
                let mut dh = [0f32; DIM];
                for c in 0..k {
                    let g = p[c];
                    if g.abs() < 1e-6 {
                        continue;
                    }
                    let w = &mut m.out[c * DIM..(c + 1) * DIM];
                    for d in 0..DIM {
                        dh[d] += g * w[d];
                        w[d] -= lr * g * h[d];
                    }
                    m.bias[c] -= lr * g;
                }
                let n = f.len().max(1) as f32;
                for &b in f {
                    let row = &mut m.emb[b * DIM..(b + 1) * DIM];
                    for d in 0..DIM {
                        row[d] -= lr * dh[d] / n;
                    }
                }
            }
        }
        m
    }

    pub fn to_bytes(&self) -> Vec<u8> {
        let mut b = MAGIC.to_vec();
        for v in [DIM, BUCKETS, self.labels.len()] {
            b.extend((v as u32).to_le_bytes());
        }
        for l in &self.labels {
            b.push(l.len() as u8);
            b.extend(l.as_bytes());
        }
        for row in self.emb.chunks(DIM) {
            let scale = row.iter().fold(0f32, |a, x| a.max(x.abs())) / 127.0;
            b.extend(scale.to_le_bytes());
            for x in row {
                b.push(if scale > 0.0 { (x / scale).round().clamp(-127.0, 127.0) as i8 as u8 } else { 0 });
            }
        }
        for x in self.out.iter().chain(&self.bias) {
            b.extend(x.to_le_bytes());
        }
        b
    }

    pub fn from_bytes(b: &[u8]) -> Option<Model> {
        if b.get(..4)? != MAGIC {
            return None;
        }
        let mut at = 4;
        let u32_at = |at: &mut usize| -> Option<usize> {
            let v = u32::from_le_bytes(b.get(*at..*at + 4)?.try_into().ok()?) as usize;
            *at += 4;
            Some(v)
        };
        let (dim, buckets, k) = (u32_at(&mut at)?, u32_at(&mut at)?, u32_at(&mut at)?);
        if dim != DIM || buckets != BUCKETS || k == 0 || k > 64 {
            return None;
        }
        let mut labels = Vec::with_capacity(k);
        for _ in 0..k {
            let n = *b.get(at)? as usize;
            labels.push(String::from_utf8(b.get(at + 1..at + 1 + n)?.to_vec()).ok()?);
            at += 1 + n;
        }
        let (mut q, mut qs) = (Vec::with_capacity(buckets * dim), Vec::with_capacity(buckets));
        for _ in 0..buckets {
            qs.push(f32::from_le_bytes(b.get(at..at + 4)?.try_into().ok()?));
            at += 4;
            q.extend(b.get(at..at + dim)?.iter().map(|x| *x as i8));
            at += dim;
        }
        let f32s = |n: usize, at: &mut usize| -> Option<Vec<f32>> {
            let raw = b.get(*at..*at + n * 4)?;
            *at += n * 4;
            Some(raw.chunks(4).map(|c| f32::from_le_bytes(c.try_into().unwrap())).collect())
        };
        let out = f32s(k * dim, &mut at)?;
        let bias = f32s(k, &mut at)?;
        (at == b.len()).then_some(Model { labels, emb: vec![], q, qs, out, bias })
    }
}
