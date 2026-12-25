# NexaFramework: the plan

NexaFramework is NexaOS's own set of building blocks for apps written in
NexaLang: windows, drawing, animation, media, saved data, AI and more. It
does for NexaOS what Apple's frameworks do for its devices, but it's ours:
our names, our look, and built on open parts NexaOS already ships.

Apple's own frameworks aren't used or copied. They're closed and run only
on Apple's devices.

Started 2026-12-25. Status: the language base (0.13) is done; no new
framework module exists yet.

## Rules for every module

1. **One style.** Same naming, `!T` for what can fail, `?T` for what may be
   missing, default values for what's rarely changed.
2. **Only what's used is linked.** An app that doesn't `use media` doesn't
   carry it.
3. **Permissions stay in NexaOS.** A module never decides what an app may
   touch; `nexa-run` and the broker do. A module that needs a new permission
   (camera, microphone, notifications) gets it before it ships.
4. **Safe C underneath.** The same hardened build, tests under the memory
   checkers, no leaks.
5. **Done means:** tests, an example app, its page in `NEXALANG.md`, and
   an entry in `WRITING_NEXA_APPS.md` when apps need to know something.
6. **Old apps keep working.** Every existing test and NexaOS app runs after
   each step.

## What we have

| Module | What it does | Still missing |
|---|---|---|
| `files`, `json`, `time` | Files, folders, trash, JSON, dates | |
| `network` | HTTPS requests and downloads | Several at once, Cancel |
| `ui` | Windows and widgets (GTK 3) | Menus, tabs, drag and drop |
| `editor` | A code editor widget | |
| `web` | Local HTML and CSS | Web pages (left out on purpose) |
| `broker` | Asks NexaOS for system changes | |

## What we'll build

| Module | What it does | Built on | In the image today |
|---|---|---|---|
| `notify` | Notifications, with buttons | NexaOS Signals | yes |
| `store` | Saved data you can search | SQLite | yes (another package brings it; make it our own choice in `build.conf`) |
| `secrets` | Passwords and keys, encrypted | libsecret | yes |
| `draw` | Shapes, text, pictures, gradients | Cairo | yes |
| `view` | Windows that update when your data changes | GTK 4 | yes |
| `motion` | Spring animation, the same as the desktop's | `nexa-spring.h` | yes |
| `charts` | Line, bar and ring charts | `draw` | with `draw` |
| `media` | Play, record, camera | GStreamer, PipeWire | yes |
| `mind` | Ask the AI, read pictures, speech | Nexa Mind | yes |
| `pdf` | Show, make and search PDFs | Poppler, Cairo | yes |
| `bluetooth` | Find devices and talk to them | BlueZ | yes |
| `game` | 2D games: sprites, sound, controllers | OpenGL ES or Vulkan | yes |

There's nothing like iCloud, a payment service or an app store account
here: those are companies' servers, not code.

## Order

**Step 1. The language.**
- 0.13 ✅ functions inside types, default and named values, generics,
  dictionaries.
- 0.14: closures and protocols. The modules below need them: `view` is
  built from closures, and `store` and `charts` take "anything that can be
  saved" or "anything that has a number".

**Step 2. Small modules that are useful at once:** `notify`, `store`,
`secrets`, `draw`. They prove the rules above on something small.

**Step 3. `view`, the big one.** You describe the window; it changes when
your data does. A sketch of how it could look (not final, and it needs
0.14):

```nx
use view

struct Counter {
    count: int = 0

    fn body(self) -> View {
        return view.column([
            view.title("{self.count}"),
            view.button("Add one", |c| { c.count += 1 }),
        ])
    }
}
```

`ui` and its event loop stay: existing apps don't have to move. Before the
design is fixed, one real app (Focus Timer) is written both ways and
compared.

**Step 4. On top of `draw` and `view`:** `motion`, `charts`, `media`,
`mind`, `pdf`.

**Step 5. Last:** `bluetooth` and `game`.

Alongside: tasks in the background that pass messages (so they can't spoil
each other's data), and completion and go-to-definition in the editor.

## Risks

- **`view` is a large design.** If it goes wrong, every app after it pays.
  That's why it waits for 0.14 and for a comparison on a real app.
- **GTK 3 and GTK 4 can't be in one program.** An app uses `ui` (GTK 3) or
  `view` (GTK 4), not both. The compiler must say so clearly.
- **Parts that come and go.** SQLite is in the image only because another
  package needs it. `store` must list it itself.
- **`mind` depends on the models installed.** An app must work, and say
  why, when there's no model.
