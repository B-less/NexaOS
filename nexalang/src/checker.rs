//! Type checker. Fills in every `Expr::ty`, reports all errors it can find
//! (one per mistake), and records what code generation needs.

use crate::ast::*;
use crate::diag::{Diag, Span};
use std::collections::{HashMap, HashSet};

/// Built-ins with special typing rules.
const SPECIAL: &[&str] = &["print", "len", "push", "pop", "to_str", "some", "unwrap_or", "ok", "err"];

/// Built-ins with a fixed signature.
pub fn fixed_builtin(name: &str) -> Option<(Vec<Type>, Type)> {
    use Type::*;
    let s = || Str;
    let maybe = |t: Type| Maybe(Box::new(t));
    let list = |t: Type| Array(Box::new(t));
    Some(match name {
        "to_float" => (vec![Int], Float),
        "to_int" => (vec![Float], Int),
        "assert" => (vec![Bool], Void),
        "parse_int" => (vec![s()], maybe(Int)),
        "parse_float" => (vec![s()], maybe(Float)),
        "find" => (vec![s(), s()], maybe(Int)),
        "contains" | "starts_with" | "ends_with" => (vec![s(), s()], Bool),
        "slice" => (vec![s(), Int, Int], s()),
        "split" => (vec![s(), s()], list(s())),
        "join" => (vec![list(s()), s()], s()),
        "trim" | "to_upper" | "to_lower" => (vec![s()], s()),
        "replace" => (vec![s(), s(), s()], s()),
        "repeat" => (vec![s(), Int], s()),
        "read_line" => (vec![], maybe(s())),
        "args" => (vec![], list(s())),
        "byte_at" => (vec![s(), Int], Int),
        "char_from_code" => (vec![Int], s()),
        "char_count" => (vec![s()], Int),
        "reverse" => (vec![s()], s()),
        "pad_start" | "pad_end" => (vec![s(), Int, s()], s()),
        // numbers (0.11): whole numbers and real numbers
        "abs" => (vec![Int], Int),
        "min" | "max" => (vec![Int, Int], Int),
        "sqrt" | "floor" | "ceil" | "round" | "absf" => (vec![Float], Float),
        "pow" | "minf" | "maxf" => (vec![Float, Float], Float),
        "exit" => (vec![Int], Void),
        _ => return std_primitive(name),
    })
}

/// C primitives only the standard modules may call (`__name`).
fn std_primitive(name: &str) -> Option<(Vec<Type>, Type)> {
    use Type::*;
    let s = || Str;
    let res = |t: Type| Result(Box::new(t));
    let list = |t: Type| Array(Box::new(t));
    Some(match name {
        "__files_read" => (vec![s()], res(s())),
        "__files_write" => (vec![s(), s()], res(Void)),
        "__files_append" => (vec![s(), s()], res(Void)),
        "__files_exists" => (vec![s()], Bool),
        "__files_size" => (vec![s()], res(s())),
        "__files_is_dir" => (vec![s()], Bool),
        "__files_list" => (vec![s()], res(list(s()))),
        "__files_make_dir" => (vec![s()], res(Void)),
        "__files_remove" => (vec![s()], res(Void)),
        "__files_copy" => (vec![s(), s()], res(Void)),
        "__files_move" => (vec![s(), s()], res(Void)),
        "__files_remove_all" => (vec![s()], res(Void)),
        "__files_modified" => (vec![s()], res(s())),
        "__files_trash" => (vec![s()], res(s())),
        "__files_restore" => (vec![s()], res(Void)),
        "__env" => (vec![s()], Maybe(Box::new(s()))),
        "__time_unix" => (vec![], Int),
        "__time_millis" => (vec![], Int),
        "__time_sleep_ms" => (vec![Int], Void),
        "__time_format" => (vec![Int, s(), Bool], res(s())),
        "__unix_request" => (vec![s(), s(), Int], res(s())),
        // windows (std/ui.nx over runtime_ui.h)
        "__ui_start" => (vec![s(), s()], res(Void)),
        "__ui_box" => (vec![Int, Bool], Int),
        "__ui_label" | "__ui_button" => (vec![Int, s(), Int], Int),
        "__ui_entry" | "__ui_list" => (vec![Int, s()], Int),
        "__ui_check" => (vec![Int, s(), Bool], Int),
        "__ui_set_text" | "__ui_tooltip" | "__ui_shortcut" => (vec![Int, s()], Void),
        "__ui_get_text" => (vec![Int], s()),
        "__ui_set_checked" | "__ui_set_enabled" | "__ui_set_visible" => (vec![Int, Bool], Void),
        "__ui_is_checked" => (vec![Int], Bool),
        "__ui_set_items" => (vec![Int, list(s())], Void),
        "__ui_selected" => (vec![Int], Int),
        "__ui_select" => (vec![Int, Int], Void),
        "__ui_slider" | "__ui_spinner" => (vec![Int, Int, Int], Int),
        "__ui_dropdown" | "__ui_progress" => (vec![Int], Int),
        "__ui_image" => (vec![Int, s()], Int),
        "__ui_separator" => (vec![Int], Int),
        "__ui_text_area" => (vec![Int, s()], Int),
        "__ui_number" => (vec![Int], Int),
        "__ui_set_number" | "__ui_set_progress" => (vec![Int, Int], Void),
        "__ui_set_image" => (vec![Int, s()], Void),
        "__ui_focus" => (vec![Int], Void),
        "__ui_status" => (vec![s(), Int], Void),
        "__ui_wait" => (vec![Int], Int),
        "__ui_event_id" | "__ui_event_num" => (vec![], Int),
        "__ui_event_text" => (vec![], s()),
        "__ui_ask_password" => (vec![s(), s()], Maybe(Box::new(s()))),
        "__ui_confirm" => (vec![s(), s(), s(), Bool], Bool),
        "__ui_code" => (vec![Int, s()], Int),
        "__ui_remove" => (vec![Int, Bool], Void),
        "__ui_to_clipboard" => (vec![s()], Void),
        "__ui_choose" => (vec![s(), s(), Bool], Maybe(Box::new(s()))),
        // 0.8: adding to code views, starting programs, the code editor
        "__ui_append" => (vec![Int, s()], Void),
        "__ui_start_program" => (vec![s(), list(s()), s()], Int),
        "__ui_program_error" => (vec![], s()),
        "__ui_stop_program" => (vec![Int], Void),
        "__web_view" => (vec![Int], Int),
        "__web_html" | "__web_file" => (vec![Int, s()], Void),
        "__editor_add" => (vec![Int], Int),
        "__editor_replace" => (vec![Int, s()], Void),
        "__editor_mark" => (vec![Int, Int, Int, Int], Void),
        "__editor_clear_marks" => (vec![Int], Void),
        "__editor_go_to" => (vec![Int, Int, Int], Void),
        // 0.10: HTTPS (method, url, [name, value, ...], body, timeout ms,
        // max bytes, save to) -> [status, url, content type, body, name, value, ...]
        "__net_request" => (vec![s(), s(), list(s()), s(), Int, Int, s()], res(list(s()))),
        _ => return None,
    })
}

/// What `value.name(...)` calls when `name` is a built-in function that
/// takes such a value first (0.13): `names.push("Ama")`, `text.trim()`.
/// The functions of dictionaries exist only this way; their names start
/// with `@` inside the compiler.
fn builtin_method(t: &Type, name: &str) -> Option<String> {
    let special = match t {
        Type::Array(_) => matches!(name, "len" | "push" | "pop"),
        Type::Str => matches!(name, "len" | "to_str"),
        Type::Int | Type::Float | Type::Bool => name == "to_str",
        Type::Maybe(_) | Type::Result(_) => name == "unwrap_or",
        Type::Dict(..) => {
            if matches!(name, "has" | "remove" | "keys" | "values") {
                return Some(format!("@{}", name));
            }
            name == "len"
        }
        _ => false,
    };
    let fixed = !name.starts_with("__")
        && !matches!(name, "assert" | "exit")
        && fixed_builtin(name).is_some_and(|(p, _)| p.first() == Some(t));
    (special || fixed).then(|| name.to_string())
}

/// Built-ins that change their first value.
fn changes_first(name: &str) -> bool {
    matches!(name, "push" | "pop" | "@remove")
}

pub fn is_builtin(name: &str) -> bool {
    SPECIAL.contains(&name) || fixed_builtin(name).is_some()
}

#[derive(Clone)]
pub struct FnSig {
    pub params: Vec<Type>,
    pub ret: Type,
    /// takes `var self`: the first value is passed by address
    pub changes_self: bool,
}

/// What a default value of a parameter or a field can be: something known
/// before the program runs, so it means the same everywhere.
fn constant(e: &Expr) -> bool {
    match &e.kind {
        ExprKind::Int(_) | ExprKind::Float(_) | ExprKind::Bool(_) | ExprKind::NoneLit => true,
        ExprKind::Str(p) => p.iter().all(|x| matches!(x, StrPiece::Lit(_))),
        ExprKind::Array(v) => v.iter().all(constant),
        ExprKind::Dict(v) => v.iter().all(|(k, v)| constant(k) && constant(v)),
        ExprKind::Variant(_, _, a) => a.iter().flatten().all(constant),
        ExprKind::StructLit(_, f) => f.iter().all(|(_, v, _)| constant(v)),
        ExprKind::Call(n, a) => n == "some" && a.iter().all(constant),
        _ => false,
    }
}

/// `t` with its type names replaced.
pub fn subst(t: &Type, b: &HashMap<String, Type>) -> Type {
    let s = |x: &Type| Box::new(subst(x, b));
    match t {
        Type::Param(n) => b.get(n).cloned().unwrap_or_else(|| t.clone()),
        Type::Array(i) => Type::Array(s(i)),
        Type::Maybe(i) => Type::Maybe(s(i)),
        Type::Result(i) => Type::Result(s(i)),
        Type::Dict(k, v) => Type::Dict(s(k), s(v)),
        Type::Struct(n, a) => Type::Struct(n.clone(), a.iter().map(|x| subst(x, b)).collect()),
        Type::Enum(n, a) => Type::Enum(n.clone(), a.iter().map(|x| subst(x, b)).collect()),
        _ => t.clone(),
    }
}

/// Learn from `actual` what the type names in `pattern` stand for. The
/// first use of a name decides; a later mismatch is reported as usual.
fn learn(pattern: &Type, actual: &Type, b: &mut HashMap<String, Type>) {
    match (pattern, actual) {
        (Type::Param(n), a) => {
            if !matches!(a, Type::Error | Type::Void | Type::Unknown) && !b.contains_key(n) {
                b.insert(n.clone(), a.clone());
            }
        }
        (Type::Array(p), Type::Array(a)) | (Type::Maybe(p), Type::Maybe(a)) | (Type::Result(p), Type::Result(a)) => learn(p, a, b),
        (Type::Dict(p, q), Type::Dict(x, y)) => {
            learn(p, x, b);
            learn(q, y, b);
        }
        (Type::Struct(m, p), Type::Struct(n, a)) | (Type::Enum(m, p), Type::Enum(n, a)) if m == n => {
            p.iter().zip(a).for_each(|(p, a)| learn(p, a, b))
        }
        _ => {}
    }
}

/// Whether every type name in the pattern is known.
fn known(t: &Type, b: &HashMap<String, Type>) -> bool {
    match t {
        Type::Param(n) => b.contains_key(n),
        Type::Array(i) | Type::Maybe(i) | Type::Result(i) => known(i, b),
        Type::Dict(k, v) => known(k, b) && known(v, b),
        Type::Struct(_, a) | Type::Enum(_, a) => a.iter().all(|x| known(x, b)),
        _ => true,
    }
}

/// Values whose type comes from where they're used (`none`, `[]`), so they
/// wait until the other values have told what the type names are.
fn needs_context(e: &Expr) -> bool {
    match &e.kind {
        ExprKind::NoneLit => true,
        ExprKind::Array(v) => v.first().is_none_or(needs_context),
        ExprKind::Dict(v) => v.first().is_none_or(|(k, x)| needs_context(k) || needs_context(x)),
        ExprKind::Call(n, a) => n == "err" || (matches!(n.as_str(), "some" | "ok") && a.first().is_none_or(needs_context)),
        _ => false,
    }
}

#[derive(Clone)]
struct ParamInfo {
    name: String,
    default: Option<Expr>,
}

struct FnInfo {
    sig: FnSig,
    public: bool,
    module: usize,
    /// its type names, the owner's first
    tparams: Vec<TypeParam>,
    params: Vec<ParamInfo>,
    has_self: bool,
}

struct TypeInfo {
    is_enum: bool,
    module: usize,
    public: bool,
    tparams: Vec<TypeParam>,
}

/// `mono::expand` turns this (where generic types and functions have type
/// names) into one without any.
pub struct Checked {
    pub struct_fields: HashMap<String, Vec<(String, Type)>>,
    /// variant name, payload types; in declaration order
    pub enum_variants: HashMap<String, Vec<(String, Vec<Type>)>>,
    /// the type names of every struct and enum
    pub type_params: HashMap<String, Vec<String>>,
    /// the type names of every function, its owner's first
    pub fn_params: HashMap<String, Vec<String>>,
    /// Every struct and enum, in declaration order (for reproducible output).
    pub named_types: Vec<Type>,
    /// keyed by canonical name: `name` in the main program, `module.name` elsewhere
    pub fns: HashMap<String, FnSig>,
}

/// Canonical name of function `name` in module `module`.
pub fn canonical(module: &str, name: &str) -> String {
    if module.is_empty() {
        name.to_string()
    } else {
        format!("{}.{}", module, name)
    }
}

struct VarInfo {
    ty: Type,
    mutable: bool,
}

struct Checker {
    structs: HashMap<String, Vec<(String, Type)>>,
    enums: HashMap<String, Vec<(String, Vec<Type>)>>,
    types: HashMap<String, TypeInfo>,
    fns: HashMap<String, FnInfo>,
    /// module names, by index
    mod_names: Vec<String>,
    /// for each module: the modules it uses (by index)
    uses: Vec<HashSet<usize>>,
    is_std: Vec<bool>,
    cur: usize,
    scopes: Vec<HashMap<String, VarInfo>>,
    ret: Type,
    loops: u32,
    errors: Vec<Diag>,
    last_call: Option<(String, Vec<Type>)>,
    /// type names usable here, and what they can do
    tparams: Vec<TypeParam>,
    /// the type `self` has here
    self_ty: Option<Type>,
    /// default values of struct fields: (struct, field)
    defaults: HashMap<(String, String), Expr>,
}

pub fn check(mods: &mut [Module]) -> Result<Checked, Vec<Diag>> {
    let mut c = Checker {
        structs: HashMap::new(),
        enums: HashMap::new(),
        types: HashMap::new(),
        fns: HashMap::new(),
        mod_names: mods.iter().map(|m| m.name.clone()).collect(),
        uses: Vec::new(),
        is_std: mods.iter().map(|m| m.is_std).collect(),
        cur: 0,
        scopes: Vec::new(),
        ret: Type::Void,
        loops: 0,
        errors: Vec::new(),
        last_call: None,
        tparams: Vec::new(),
        self_ty: None,
        defaults: HashMap::new(),
    };
    for m in mods.iter() {
        let set: HashSet<usize> = m
            .prog
            .uses
            .iter()
            .filter_map(|(u, _)| mods.iter().position(|x| x.name == *u))
            .collect();
        c.uses.push(set);
    }

    // 1. type names (structs and enums share one namespace across files)
    let mut named_types = Vec::new();
    // standard modules first, so a clash with one is reported in the
    // program's own file, where it can be fixed
    let mut order: Vec<usize> = (0..mods.len()).collect();
    order.sort_by_key(|&i| !mods[i].is_std);
    for mi in order {
        let m = &mods[mi];
        c.cur = mi;
        for (name, span, is_enum, public, tparams) in m
            .prog
            .structs
            .iter()
            .map(|s| (&s.name, s.span, false, s.public, &s.tparams))
            .chain(m.prog.enums.iter().map(|e| (&e.name, e.span, true, e.public, &e.tparams)))
        {
            if let Some(prev) = c.types.get(name) {
                let msg = if prev.module == mi {
                    format!("the type `{}` is defined twice", name)
                } else {
                    format!("the type `{}` is also defined in {}; type names must be different across files", name, c.where_is(prev.module))
                };
                c.err(span, msg);
                continue;
            }
            c.types.insert(name.clone(), TypeInfo { is_enum, module: mi, public, tparams: tparams.clone() });
            named_types.push(if is_enum { Type::Enum(name.clone(), vec![]) } else { Type::Struct(name.clone(), vec![]) });
        }
        c.stamp();
    }
    // 2. struct fields and enum variants
    for (mi, m) in mods.iter().enumerate() {
        c.cur = mi;
        for s in &m.prog.structs {
            c.enter_types(&s.tparams);
            let mut fields = Vec::new();
            let mut fseen = HashSet::new();
            for f in &s.fields {
                if !fseen.insert(f.name.clone()) {
                    c.err(f.span, format!("field `{}` appears twice in `{}`", f.name, s.name));
                }
                let t = c.resolve(&f.ty);
                if t == Type::Void {
                    c.err(f.ty.span(), "a field can't have the type `void`");
                }
                if s.public {
                    c.exposes(&t, f.ty.span(), &format!("pub struct `{}`", s.name));
                }
                fields.push((f.name.clone(), t));
            }
            c.structs.entry(s.name.clone()).or_insert(fields);
        }
        for e in &m.prog.enums {
            c.enter_types(&e.tparams);
            let mut vs = Vec::new();
            let mut vseen = HashSet::new();
            if e.variants.is_empty() {
                c.err(e.span, format!("enum `{}` needs at least one variant", e.name));
            }
            for v in &e.variants {
                if !vseen.insert(v.name.clone()) {
                    c.err(v.span, format!("variant `{}` appears twice in `{}`", v.name, e.name));
                }
                let mut tys = Vec::new();
                for t in &v.payload {
                    let r = c.resolve(t);
                    if r == Type::Void {
                        c.err(t.span(), "a variant can't hold `void`");
                    }
                    if e.public {
                        c.exposes(&r, t.span(), &format!("pub enum `{}`", e.name));
                    }
                    tys.push(r);
                }
                vs.push((v.name.clone(), tys));
            }
            c.enums.entry(e.name.clone()).or_insert(vs);
        }
        c.tparams.clear();
        c.stamp();
    }
    // 3. a type can't contain itself by value
    c.check_cycles(mods);
    // default values of fields (0.13)
    for (mi, m) in mods.iter().enumerate() {
        c.cur = mi;
        for s in &m.prog.structs {
            c.enter_types(&s.tparams);
            for f in &s.fields {
                let Some(d) = &f.default else { continue };
                let mut d = d.clone();
                if holds_struct(&d) {
                    c.errors.push(
                        Diag::new(d.span, format!("the default value of the field `{}` can't be a struct", f.name))
                            .hint("make the field a `?` value with the default `none`, or give the value where the struct is made"),
                    );
                    continue;
                }
                let want = c.structs[&s.name].iter().find(|(n, _)| *n == f.name).map(|(_, t)| t.clone());
                if let Some(want) = want {
                    c.default_value(&mut d, &want);
                }
                c.defaults.insert((s.name.clone(), f.name.clone()), d);
            }
        }
        c.tparams.clear();
        c.stamp();
    }

    // 4. function signatures
    for (mi, m) in mods.iter().enumerate() {
        c.cur = mi;
        for f in &m.prog.fns {
            if f.owner.is_none() && is_builtin(&f.name) {
                c.err(f.span, format!("`{}` is a built-in function; pick another name", f.name));
                continue;
            }
            if f.name.starts_with("__") && !m.is_std {
                c.err(f.span, "names starting with `__` are reserved for the standard modules");
            }
            if !lower_name(&f.name) {
                c.err(f.span, format!("function names start with a lowercase letter: `{}`", lowercase(&f.name)));
            }
            let key = canonical(&m.name, &f.local_name());
            if c.fns.contains_key(&key) {
                c.err(f.span, format!("function `{}` is defined twice", f.name));
                continue;
            }
            let mut tparams = Vec::new();
            c.self_ty = None;
            if let Some(o) = &f.owner {
                // a type defined twice was reported already
                let Some(info) = c.types.get(o).filter(|i| i.module == mi) else { continue };
                tparams = info.tparams.clone();
                let own = tparams.iter().map(|p| Type::Param(p.name.clone())).collect();
                c.self_ty = Some(if info.is_enum { Type::Enum(o.clone(), own) } else { Type::Struct(o.clone(), own) });
                if c.structs.get(o).is_some_and(|fs| fs.iter().any(|(n, _)| *n == f.name)) {
                    c.err(f.span, format!("the function `{}` has the same name as a field of `{}`; pick another name", f.name, o));
                }
            }
            for p in &f.tparams {
                if tparams.iter().any(|q| q.name == p.name) {
                    c.err(p.span, format!("the type name `{}` already exists here", p.name));
                }
            }
            tparams.extend(f.tparams.iter().cloned());
            c.enter_types(&tparams);
            let params: Vec<Type> = f.params.iter().map(|p| c.resolve(&p.ty)).collect();
            for (p, t) in f.params.iter().zip(&params) {
                if *t == Type::Void {
                    c.err(p.ty.span(), "a parameter can't have the type `void`");
                }
                if f.public && p.name != "self" {
                    c.exposes(t, p.ty.span(), &format!("pub fn `{}`", f.name));
                }
            }
            let ret = match &f.ret {
                Some(t) => c.resolve(t),
                None => Type::Void,
            };
            if let (true, Some(t)) = (f.public, &f.ret) {
                c.exposes(&ret, t.span(), &format!("pub fn `{}`", f.name));
            }
            let mut infos = Vec::new();
            for (p, t) in f.params.iter().zip(&params) {
                let mut default = p.default.clone();
                if let Some(d) = &mut default {
                    c.default_value(d, t);
                } else if infos.iter().any(|i: &ParamInfo| i.default.is_some()) {
                    c.errors.push(
                        Diag::new(p.span, format!("`{}` needs a default value too, because one before it has one", p.name))
                            .hint("put the parameters with default values last"),
                    );
                }
                infos.push(ParamInfo { name: p.name.clone(), default });
            }
            let sig = FnSig { params, ret, changes_self: f.changes_self };
            c.fns.insert(key, FnInfo { sig, public: f.public, module: mi, tparams, params: infos, has_self: f.has_self });
        }
        c.tparams.clear();
        c.self_ty = None;
        c.stamp();
    }
    c.cur = 0;
    match c.fns.get("main") {
        None => c.err(Span::new(1, 1), "the program has no `fn main()`"),
        Some(info) => {
            let m = mods[0].prog.fns.iter().find(|f| f.name == "main" && f.owner.is_none()).unwrap();
            let ok_ret = matches!(&info.sig.ret, Type::Void) || info.sig.ret == Type::Result(Box::new(Type::Void));
            if !info.sig.params.is_empty() || !ok_ret || !info.tparams.is_empty() {
                c.errors.push(
                    Diag::new(m.span, "`main` takes no parameters and returns nothing (or `!void`)")
                        .hint("write `fn main() { ... }`, or `fn main() -> !void { ... }` to use `?` in it"),
                );
            }
        }
    }
    c.stamp();

    // 5. bodies
    for (mi, m) in mods.iter_mut().enumerate() {
        c.cur = mi;
        let mname = m.name.clone();
        for f in m.prog.fns.iter_mut() {
            let key = canonical(&mname, &f.local_name());
            let (sig, tparams) = match c.fns.get(&key) {
                Some(s) if s.module == mi => (s.sig.clone(), s.tparams.clone()),
                _ => continue,
            };
            c.tparams = tparams;
            c.self_ty = if f.has_self { sig.params.first().cloned() } else { None };
            c.ret = sig.ret.clone();
            c.scopes = vec![HashMap::new()];
            for (i, (p, t)) in f.params.iter().zip(sig.params).enumerate() {
                c.declare(&p.name, t, i == 0 && f.changes_self, p.span);
            }
            c.block(&mut f.body, false);
            if let Flow::Recurses(span) = block_flow(&f.body, &key) {
                c.errors.push(
                    Diag::new(span, format!("`{}` always calls itself here, before it can return, so it would never finish", f.name))
                        .hint("make it stop first: return before this call when the work is done (for example `if n == 0 { return ... }`)"),
                );
            }
            if sig.ret != Type::Void && sig.ret != Type::Error && !always_returns(&f.body) {
                let hint = if sig.ret == Type::Result(Box::new(Type::Void)) {
                    "add `return ok()` at the end"
                } else {
                    "add a `return` at the end"
                };
                c.errors.push(
                    Diag::new(f.end, format!("`{}` can reach its end without returning a value (of type `{}`)", f.name, sig.ret))
                        .hint(hint),
                );
            }
        }
        c.stamp();
    }

    if c.errors.is_empty() {
        let names = |ps: &[TypeParam]| ps.iter().map(|p| p.name.clone()).collect::<Vec<_>>();
        let type_params = c.types.iter().map(|(k, v)| (k.clone(), names(&v.tparams))).collect();
        let fn_params = c.fns.iter().map(|(k, v)| (k.clone(), names(&v.tparams))).collect();
        let fns = c.fns.into_iter().map(|(k, v)| (k, v.sig)).collect();
        Ok(Checked { struct_fields: c.structs, enum_variants: c.enums, type_params, fn_params, named_types, fns })
    } else {
        // "no `fn main()`" is about the whole program, not line 1: it comes
        // last, so the first mistake shown doesn't depend on whether the
        // file starts with an empty line (0.9: found by fuzzing `fmt`)
        let whole = |d: &Diag| d.msg.starts_with("the program has no `fn main()`");
        c.errors.sort_by_key(|d| (whole(d), d.file, d.span.line, d.span.col));
        Err(c.errors)
    }
}

// ---- functions that always call themselves --------------------------------
//
// A function that, on every path, calls itself before it can return never
// finishes (it runs out of stack). This finds the plain cases with certainty:
// it only says `Recurses` when no `return`, `?` or `exit` can come first.

#[derive(Clone, Copy, PartialEq)]
enum Flow {
    /// every path reaches a call to the function itself (here)
    Recurses(Span),
    /// some path may leave the function (or the program) first
    MayLeave,
    /// carries on to the next statement
    FallsThrough,
}

fn block_flow(stmts: &[Stmt], me: &str) -> Flow {
    for s in stmts {
        let f = stmt_flow(s, me);
        if f != Flow::FallsThrough {
            return f;
        }
    }
    Flow::FallsThrough
}

/// The flow of an expression that's always evaluated.
fn expr_flow(e: &Expr, me: &str) -> Flow {
    if may_leave(e) {
        return Flow::MayLeave;
    }
    match self_call(e, me) {
        Some(span) => Flow::Recurses(span),
        None => Flow::FallsThrough,
    }
}

fn stmt_flow(s: &Stmt, me: &str) -> Flow {
    match s {
        Stmt::Let { value, .. } => expr_flow(value, me),
        Stmt::Assign { target, value, .. } => match expr_flow(target, me) {
            Flow::FallsThrough => expr_flow(value, me),
            f => f,
        },
        Stmt::Expr(e) => expr_flow(e, me),
        Stmt::Return { value: Some(e), .. } => match expr_flow(e, me) {
            Flow::Recurses(sp) => Flow::Recurses(sp),
            _ => Flow::MayLeave,
        },
        Stmt::Return { value: None, .. } => Flow::MayLeave,
        Stmt::If { cond, then, els } => {
            let c = expr_flow(cond, me);
            if c != Flow::FallsThrough {
                return c;
            }
            let t = block_flow(then, me);
            let e = els.as_ref().map_or(Flow::FallsThrough, |b| block_flow(b, me));
            match (t, e) {
                (Flow::Recurses(sp), Flow::Recurses(_)) => Flow::Recurses(sp),
                (Flow::MayLeave, _) | (_, Flow::MayLeave) => Flow::MayLeave,
                _ => Flow::FallsThrough,
            }
        }
        Stmt::Match { value, arms, .. } => {
            let v = expr_flow(value, me);
            if v != Flow::FallsThrough {
                return v;
            }
            let flows: Vec<Flow> = arms.iter().map(|a| block_flow(&a.body, me)).collect();
            if !flows.is_empty() && flows.iter().all(|f| matches!(f, Flow::Recurses(_))) {
                return flows[0];
            }
            if flows.contains(&Flow::MayLeave) {
                return Flow::MayLeave;
            }
            Flow::FallsThrough
        }
        // the condition or range is evaluated at least once; the body
        // maybe never
        Stmt::While { cond, body } => loop_flow(&[cond], body, me),
        Stmt::ForRange { start, end, body, .. } => loop_flow(&[start, end], body, me),
        Stmt::ForEach { iter, body, .. } => loop_flow(&[iter], body, me),
        Stmt::Break(_) | Stmt::Continue(_) => Flow::MayLeave,
    }
}

fn loop_flow(heads: &[&Expr], body: &[Stmt], me: &str) -> Flow {
    for h in heads {
        let f = expr_flow(h, me);
        if f != Flow::FallsThrough {
            return f;
        }
    }
    if body.iter().any(stmt_may_leave) {
        Flow::MayLeave
    } else {
        Flow::FallsThrough
    }
}

/// Whether running this statement could leave the function or the program.
fn stmt_may_leave(s: &Stmt) -> bool {
    let b = |blk: &Vec<Stmt>| blk.iter().any(stmt_may_leave);
    match s {
        Stmt::Return { .. } => true,
        Stmt::Let { value, .. } | Stmt::Expr(value) => may_leave(value),
        Stmt::Assign { target, value, .. } => may_leave(target) || may_leave(value),
        Stmt::If { cond, then, els } => may_leave(cond) || b(then) || els.as_ref().is_some_and(b),
        Stmt::While { cond, body } => may_leave(cond) || b(body),
        Stmt::ForRange { start, end, body, .. } => may_leave(start) || may_leave(end) || b(body),
        Stmt::ForEach { iter, body, .. } => may_leave(iter) || b(body),
        Stmt::Match { value, arms, .. } => may_leave(value) || arms.iter().any(|a| b(&a.body)),
        Stmt::Break(_) | Stmt::Continue(_) => false,
    }
}

fn children(e: &Expr) -> Vec<&Expr> {
    match &e.kind {
        ExprKind::Unary(_, a) | ExprKind::Field(a, _) | ExprKind::Try(a) => vec![a],
        ExprKind::Binary(_, a, b) | ExprKind::Index(a, b) => vec![a, b],
        ExprKind::Call(_, args) | ExprKind::Array(args) | ExprKind::TypeCall(_, _, args) => args.iter().collect(),
        ExprKind::Method(a, _, args) => std::iter::once(&**a).chain(args).collect(),
        ExprKind::Dict(items) => items.iter().flat_map(|(k, v)| [k, v]).collect(),
        ExprKind::Named(_, a) => vec![a],
        ExprKind::Variant(_, _, Some(args)) => args.iter().collect(),
        ExprKind::StructLit(_, fields) => fields.iter().map(|(_, e, _)| e).collect(),
        ExprKind::Str(pieces) => pieces
            .iter()
            .filter_map(|p| match p {
                StrPiece::Expr(e) => Some(e),
                StrPiece::Lit(_) => None,
            })
            .collect(),
        _ => vec![],
    }
}

/// `?` or `exit(...)` anywhere in the expression.
fn may_leave(e: &Expr) -> bool {
    matches!(&e.kind, ExprKind::Try(_)) || matches!(&e.kind, ExprKind::Call(n, _) if n == "exit") || children(e).into_iter().any(may_leave)
}

/// A call to `me` that's always evaluated (not on the right of `and`/`or`).
fn self_call(e: &Expr, me: &str) -> Option<Span> {
    match &e.kind {
        ExprKind::Call(n, _) if n == me => Some(e.span),
        ExprKind::Binary(BinOp::And | BinOp::Or, a, _) => self_call(a, me),
        _ => children(e).into_iter().find_map(|c| self_call(c, me)),
    }
}

fn lower_name(n: &str) -> bool {
    n.starts_with(|c: char| c.is_ascii_lowercase() || c == '_')
}

fn lowercase(s: &str) -> String {
    let mut c = s.chars();
    match c.next() {
        Some(f) => f.to_ascii_lowercase().to_string() + c.as_str(),
        None => String::new(),
    }
}

/// A struct made anywhere in a default value.
fn holds_struct(e: &Expr) -> bool {
    matches!(e.kind, ExprKind::StructLit(..)) || children(e).into_iter().any(holds_struct)
}

fn printable(t: &Type) -> bool {
    matches!(t, Type::Int | Type::Float | Type::Bool | Type::Str | Type::Error)
}

/// Same type, treating an already-reported error as matching anything.
pub fn same(a: &Type, b: &Type) -> bool {
    match (a, b) {
        (Type::Error, _) | (_, Type::Error) => true,
        (Type::Array(x), Type::Array(y)) | (Type::Maybe(x), Type::Maybe(y)) | (Type::Result(x), Type::Result(y)) => same(x, y),
        (Type::Dict(k, v), Type::Dict(x, y)) => same(k, x) && same(v, y),
        (Type::Struct(m, x), Type::Struct(n, y)) | (Type::Enum(m, x), Type::Enum(n, y)) => {
            m == n && x.len() == y.len() && x.iter().zip(y).all(|(a, b)| same(a, b))
        }
        _ => a == b,
    }
}

/// Named types held by value inside `t` (lists and dictionaries hold a
/// reference, so they don't count). `inline` says which type names of a
/// generic type it holds by value.
fn by_value_names(t: &Type, inline: &HashMap<String, Vec<bool>>, out: &mut Vec<String>) {
    match t {
        Type::Struct(n, a) | Type::Enum(n, a) => {
            out.push(n.clone());
            for (i, x) in a.iter().enumerate() {
                if inline.get(n).is_some_and(|v| v[i]) {
                    by_value_names(x, inline, out);
                }
            }
        }
        Type::Maybe(i) | Type::Result(i) => by_value_names(i, inline, out),
        _ => {}
    }
}

/// Whether `t` holds a value of the type name `p` by value.
fn holds_param(t: &Type, p: &str, inline: &HashMap<String, Vec<bool>>) -> bool {
    match t {
        Type::Param(n) => n == p,
        Type::Struct(n, a) | Type::Enum(n, a) => {
            a.iter().enumerate().any(|(i, x)| inline.get(n).is_some_and(|v| v[i]) && holds_param(x, p, inline))
        }
        Type::Maybe(i) | Type::Result(i) => holds_param(i, p, inline),
        _ => false,
    }
}

/// The variable at the root of `a.b[i].c`, if there is one.
pub fn root_var(e: &Expr) -> Option<&str> {
    match &e.kind {
        ExprKind::Var(n) => Some(n),
        ExprKind::Field(b, _) | ExprKind::Index(b, _) => root_var(b),
        _ => None,
    }
}

fn always_returns(b: &Block) -> bool {
    b.iter().any(|s| match s {
        Stmt::Return { .. } => true,
        Stmt::If { then, els: Some(e), .. } => always_returns(then) && always_returns(e),
        Stmt::While { cond, body } => matches!(cond.kind, ExprKind::Bool(true)) && !breaks(body),
        // the checker makes every match exhaustive
        Stmt::Match { arms, .. } => arms.iter().all(|a| always_returns(&a.body)),
        _ => false,
    })
}

/// Does this loop body `break` out of *this* loop?
fn breaks(b: &Block) -> bool {
    b.iter().any(|s| match s {
        Stmt::Break(_) => true,
        Stmt::If { then, els, .. } => breaks(then) || els.as_ref().is_some_and(breaks),
        Stmt::Match { arms, .. } => arms.iter().any(|a| breaks(&a.body)),
        _ => false, // breaks inside nested loops belong to those loops
    })
}

/// Whether a value of type `t` could fit the pattern `p` once its type
/// names are known.
fn fits_shape(p: &Type, t: &Type) -> bool {
    match (p, t) {
        (Type::Param(_), _) | (_, Type::Error) => true,
        (Type::Array(a), Type::Array(b)) | (Type::Maybe(a), Type::Maybe(b)) | (Type::Result(a), Type::Result(b)) => fits_shape(a, b),
        (Type::Dict(a, b), Type::Dict(c, d)) => fits_shape(a, c) && fits_shape(b, d),
        (Type::Struct(m, a), Type::Struct(n, b)) | (Type::Enum(m, a), Type::Enum(n, b)) => {
            m == n && a.iter().zip(b).all(|(x, y)| fits_shape(x, y))
        }
        _ => p == t,
    }
}

impl Checker {
    fn err(&mut self, span: Span, msg: impl Into<String>) {
        self.errors.push(Diag::new(span, msg));
    }

    fn where_is(&self, module: usize) -> String {
        if self.mod_names[module].is_empty() {
            "the main program".to_string()
        } else {
            format!("module `{}`", self.mod_names[module])
        }
    }

    /// Stamp errors that don't know their file yet with the current one.
    fn stamp(&mut self) {
        for d in self.errors.iter_mut() {
            if d.file.is_none() {
                d.file = Some(self.cur);
            }
        }
    }

    /// Is the named type usable from the current module? Reports if not.
    fn visible(&mut self, name: &str, span: Span) -> bool {
        let Some(info) = self.types.get(name) else { return true };
        if info.module == self.cur {
            return true;
        }
        let (m, public) = (info.module, info.public);
        if !public {
            let w = self.where_is(m);
            self.errors.push(
                Diag::new(span, format!("`{}` is private to {}", name, w)).hint("mark it `pub` there to share it"),
            );
            return false;
        }
        if !self.uses[self.cur].contains(&m) {
            let mn = self.mod_names[m].clone();
            self.errors.push(
                Diag::new(span, format!("`{}` comes from module `{}`", name, mn)).hint(format!("add `use {}` at the top", mn)),
            );
            return false;
        }
        true
    }

    /// A pub item mustn't mention a private type of its own module.
    fn exposes(&mut self, t: &Type, span: Span, what: &str) {
        match t {
            Type::Struct(n, a) | Type::Enum(n, a) => {
                for x in a {
                    self.exposes(x, span, what);
                }
                if let Some(info) = self.types.get(n) {
                    if !info.public && info.module == self.cur {
                        let n = n.clone();
                        self.errors.push(
                            Diag::new(span, format!("{} uses `{}`, which is private", what, n))
                                .hint(format!("mark `{}` as `pub` too", n)),
                        );
                    }
                }
            }
            Type::Array(i) | Type::Maybe(i) | Type::Result(i) => self.exposes(i, span, what),
            Type::Dict(k, v) => {
                self.exposes(k, span, what);
                self.exposes(v, span, what);
            }
            _ => {}
        }
    }

    /// Make these type names usable, and check they don't hide a type.
    fn enter_types(&mut self, ps: &[TypeParam]) {
        for p in ps {
            if self.types.contains_key(&p.name) {
                self.err(p.span, format!("`{}` is already defined twice: as a type, and as a name for a type here", p.name));
            }
        }
        self.tparams = ps.to_vec();
    }

    /// Whether values of this type can do what a limit asks (0.13).
    fn can(&self, t: &Type, l: Limit) -> bool {
        match t {
            Type::Error => true,
            Type::Param(n) => self.tparams.iter().find(|p| p.name == *n).is_some_and(|p| {
                p.limits.iter().any(|&x| x == l || (l == Limit::Equal && matches!(x, Limit::Ordered | Limit::Key)))
            }),
            _ => match l {
                Limit::Equal => match t {
                    Type::Enum(n, _) => self.plain_enum(n),
                    _ => matches!(t, Type::Int | Type::Float | Type::Bool | Type::Str),
                },
                Limit::Ordered => matches!(t, Type::Int | Type::Float | Type::Str),
                Limit::Text => printable(t),
                Limit::Key => matches!(t, Type::Int | Type::Str),
            },
        }
    }

    /// Check the types a generic function or type is used with.
    fn check_limits(&mut self, what: &str, ps: &[TypeParam], args: &[Type], span: Span) {
        for (p, a) in ps.iter().zip(args) {
            for &l in &p.limits {
                if !self.can(a, l) {
                    let hint = match (a, l) {
                        (Type::Param(n), _) => format!("add the limit: `<{}: {}>`", n, l.name()),
                        (_, Limit::Equal) => "numbers, text, `bool` and enums without values can be compared".into(),
                        (_, Limit::Ordered) => "numbers and text have an order".into(),
                        (_, Limit::Text) => "numbers, text and `bool` can be put into text".into(),
                        (_, Limit::Key) => "keys are `int` or `str`".into(),
                    };
                    self.errors.push(
                        Diag::new(span, format!("`{}` needs a type that is `{}`, but `{}` isn't", what, l.name(), a)).hint(hint),
                    );
                }
            }
        }
    }

    /// Check a default value where it's written.
    fn default_value(&mut self, d: &mut Expr, want: &Type) {
        if !constant(d) {
            self.errors.push(
                Diag::new(d.span, "a default value must be known before the program runs")
                    .hint("use a plain value like `10`, `\"text\"`, `none` or `[]`"),
            );
            return;
        }
        let old = std::mem::replace(&mut self.scopes, vec![HashMap::new()]);
        let t = self.expr(d, Some(want));
        self.scopes = old;
        if !same(want, &t) {
            self.mismatch(d.span, want, &t);
        }
    }

    /// The type of a dictionary, or a message about its key.
    fn dict_type(&mut self, k: Type, v: Type, span: Span) -> Type {
        if k == Type::Error || v == Type::Error {
            return Type::Error;
        }
        if !self.can(&k, Limit::Key) {
            let d = Diag::new(span, format!("a `{}` can't be the key of a dictionary", k));
            self.errors.push(match &k {
                Type::Param(n) => d.hint(format!("add the limit: `<{}: Key>`", n)),
                _ => d.hint("keys are `int` or `str`"),
            });
            return Type::Error;
        }
        if v == Type::Void {
            self.err(span, "a dictionary can't hold `void`");
            return Type::Error;
        }
        Type::Dict(Box::new(k), Box::new(v))
    }

    /// `name<args>` as a type; reports a wrong number of types or a limit.
    fn named_type(&mut self, n: &str, args: Vec<Type>, span: Span) -> Type {
        let Some(info) = self.types.get(n) else { return Type::Error };
        let (is_enum, ps) = (info.is_enum, info.tparams.clone());
        if !self.visible(n, span) || args.contains(&Type::Error) {
            return Type::Error;
        }
        if args.len() != ps.len() {
            let names: Vec<String> = ps.iter().map(|p| p.name.clone()).collect();
            let d = Diag::new(span, format!("the type `{}` is made with {} type(s), but {} were given", n, ps.len(), args.len()));
            self.errors.push(if ps.is_empty() {
                d.hint(format!("write just `{}`", n))
            } else {
                d.hint(format!("write a type for each name: `{}<{}>`", n, names.join(", ")))
            });
            return Type::Error;
        }
        self.check_limits(n, &ps, &args, span);
        if is_enum {
            Type::Enum(n.to_string(), args)
        } else {
            Type::Struct(n.to_string(), args)
        }
    }

    fn resolve(&mut self, t: &TypeExpr) -> Type {
        match t {
            TypeExpr::Array(inner, s) => {
                let i = self.resolve(inner);
                if i == Type::Void {
                    self.err(*s, "a list can't hold `void`");
                    return Type::Error;
                }
                Type::Array(Box::new(i))
            }
            TypeExpr::Maybe(inner, s) => {
                let i = self.resolve(inner);
                if i == Type::Void {
                    self.err(*s, "`?void` isn't a type");
                    return Type::Error;
                }
                Type::Maybe(Box::new(i))
            }
            TypeExpr::Result(inner, _) => {
                let i = self.resolve(inner);
                if i == Type::Error {
                    return Type::Error;
                }
                Type::Result(Box::new(i))
            }
            TypeExpr::Dict(k, v, s) => {
                let (kt, vt) = (self.resolve(k), self.resolve(v));
                self.dict_type(kt, vt, *s)
            }
            TypeExpr::Generic(n, args, s) => {
                let mut ts = Vec::new();
                for a in args {
                    let t = self.resolve(a);
                    if t == Type::Void {
                        self.err(a.span(), "`void` can't be used here");
                    }
                    ts.push(if t == Type::Void { Type::Error } else { t });
                }
                if !self.types.contains_key(n) {
                    let msg = if self.tparams.iter().any(|p| p.name == *n) || lower_name(n) {
                        format!("the type `{}` isn't made with other types", n)
                    } else {
                        format!("unknown type `{}`", n)
                    };
                    self.err(*s, msg);
                    return Type::Error;
                }
                self.named_type(n, ts, *s)
            }
            TypeExpr::Named(n, _) if n == "self" && self.self_ty.is_some() => self.self_ty.clone().unwrap(),
            TypeExpr::Named(n, _) if self.tparams.iter().any(|p| p.name == *n) => Type::Param(n.clone()),
            TypeExpr::Named(n, s) => match n.as_str() {
                "int" => Type::Int,
                "float" => Type::Float,
                "bool" => Type::Bool,
                "str" => Type::Str,
                "void" => Type::Void,
                _ => match self.types.contains_key(n) {
                    true => self.named_type(n, vec![], *s),
                    false => {
                        let hint = match n.as_str() {
                            "string" | "String" => Some("the string type is `str`"),
                            "i64" | "i32" | "integer" | "long" => Some("the integer type is `int`"),
                            "f64" | "double" | "number" => Some("the decimal type is `float`"),
                            "boolean" => Some("the type is `bool`"),
                            "Option" | "Optional" | "Maybe" => Some("write `?T`, like `?int`"),
                            "Result" => Some("write `!T`, like `!str`"),
                            "Dict" | "Map" | "dict" | "map" => Some("write `{K: V}`, like `{str: int}`"),
                            "List" | "Array" | "list" => Some("write `[T]`, like `[int]`"),
                            _ => None,
                        };
                        let mut d = Diag::new(*s, format!("unknown type `{}`", n));
                        if let Some(h) = hint {
                            d = d.hint(h);
                        }
                        self.errors.push(d);
                        Type::Error
                    }
                },
            },
        }
    }

    fn check_cycles(&mut self, mods: &[Module]) {
        // which type names each generic type holds by value: grows until
        // nothing changes
        let mut inline: HashMap<String, Vec<bool>> =
            self.types.iter().map(|(n, i)| (n.clone(), vec![false; i.tparams.len()])).collect();
        loop {
            let mut next = inline.clone();
            for (n, i) in &self.types {
                let mut held: Vec<&Type> = self.structs.get(n).into_iter().flatten().map(|(_, t)| t).collect();
                held.extend(self.enums.get(n).into_iter().flatten().flat_map(|(_, ts)| ts));
                for (k, p) in i.tparams.iter().enumerate() {
                    if held.iter().any(|t| holds_param(t, &p.name, &inline)) {
                        next.get_mut(n).unwrap()[k] = true;
                    }
                }
            }
            if next == inline {
                break;
            }
            inline = next;
        }
        let mut deps: HashMap<String, (Vec<String>, Span, usize)> = HashMap::new();
        for (mi, m) in mods.iter().enumerate() {
        let prog = &m.prog;
        for s in &prog.structs {
            let mut d = Vec::new();
            for (_, t) in self.structs.get(&s.name).into_iter().flatten() {
                by_value_names(t, &inline, &mut d);
            }
            deps.insert(s.name.clone(), (d, s.span, mi));
        }
        for e in &prog.enums {
            let mut d = Vec::new();
            for (_, ts) in self.enums.get(&e.name).into_iter().flatten() {
                for t in ts {
                    by_value_names(t, &inline, &mut d);
                }
            }
            deps.insert(e.name.clone(), (d, e.span, mi));
        }
        }
        // 0 unvisited, 1 in progress, 2 done
        let mut state: HashMap<String, u8> = HashMap::new();
        let mut names: Vec<&String> = deps.keys().collect();
        names.sort();
        let mut reported = HashSet::new();
        for n in names {
            self.visit(n, &deps, &mut state, &mut reported);
        }
    }

    fn visit(
        &mut self,
        n: &str,
        deps: &HashMap<String, (Vec<String>, Span, usize)>,
        state: &mut HashMap<String, u8>,
        reported: &mut HashSet<String>,
    ) {
        if state.get(n).copied().unwrap_or(0) != 0 {
            return;
        }
        state.insert(n.to_string(), 1);
        if let Some((ds, span, mi)) = deps.get(n) {
            for d in ds {
                match state.get(d).copied().unwrap_or(0) {
                    1 => {
                        if reported.insert(d.clone()) {
                            let mut diag = Diag::new(*span, format!("`{}` contains itself, so it would be infinitely big", d))
                                .hint("hold it in a list instead, like `children: [Node]`");
                            diag.file = Some(*mi);
                            self.errors.push(diag);
                        }
                    }
                    0 => self.visit(d, deps, state, reported),
                    _ => {}
                }
            }
        }
        state.insert(n.to_string(), 2);
    }

    fn lookup(&self, n: &str) -> Option<&VarInfo> {
        self.scopes.iter().rev().find_map(|s| s.get(n))
    }

    fn declare(&mut self, name: &str, ty: Type, mutable: bool, span: Span) {
        if !lower_name(name) {
            self.errors.push(
                Diag::new(span, format!("names of values start with a lowercase letter: `{}`", lowercase(name)))
                    .hint("names starting with a capital letter are for types"),
            );
        }
        if self.lookup(name).is_some() {
            self.errors.push(
                Diag::new(span, format!("`{}` already exists here", name))
                    .hint("NexaLang doesn't allow reusing a name in an inner block; pick a new name"),
            );
        }
        // Values may share a name with a function (`let ok = ...`, a
        // parameter called `value`): values are never called and functions
        // are never used as values, so the two can't be confused.
        self.scopes.last_mut().unwrap().insert(name.to_string(), VarInfo { ty, mutable });
    }

    fn block(&mut self, b: &mut Block, new_scope: bool) {
        if new_scope {
            self.scopes.push(HashMap::new());
        }
        let mut done = false;
        for s in b.iter_mut() {
            if done {
                let sp = stmt_span(s);
                self.err(sp, "this code can never run (it comes after `return`, `break` or `continue`)");
                break;
            }
            self.stmt(s);
            if matches!(s, Stmt::Return { .. } | Stmt::Break(_) | Stmt::Continue(_)) {
                done = true;
            }
        }
        if new_scope {
            self.scopes.pop();
        }
    }

    fn need_mutable(&mut self, target: &Expr, span: Span, what: &str) {
        match root_var(target) {
            None => self.err(span, format!("can't {} this", what)),
            Some(n) => {
                if let Some(v) = self.lookup(n) {
                    if !v.mutable && n == "self" && self.self_ty.is_some() {
                        self.errors.push(
                            Diag::new(span, format!("can't {} `self`: this function takes plain `self`", what))
                                .hint("write `var self` as its first parameter"),
                        );
                    } else if !v.mutable {
                        let n = n.to_string();
                        self.errors.push(
                            Diag::new(span, format!("can't {} `{}`: it was made with `let` (or is a parameter)", what, n))
                                .hint(format!("make it changeable with `var {} = ...`", n)),
                        );
                    }
                }
            }
        }
    }

    fn stmt(&mut self, s: &mut Stmt) {
        match s {
            Stmt::Let { name, mutable, ty, value, span } => {
                let want = ty.as_ref().map(|t| self.resolve(t));
                let got = self.expr(value, want.as_ref());
                if got == Type::Void {
                    self.err(value.span, "this doesn't produce a value");
                }
                let t = match want {
                    Some(w) => {
                        if !same(&w, &got) {
                            self.mismatch(value.span, &w, &got);
                        }
                        w
                    }
                    None => got,
                };
                self.declare(name, t, *mutable, *span);
            }
            Stmt::Assign { target, op, value, span } => {
                let mut tt = self.expr(target, None);
                // `ages["Ama"] = 3` puts a value in (0.13)
                if let ExprKind::Index(b, _) = &target.kind {
                    if let Type::Dict(_, v) = &b.ty {
                        tt = (**v).clone();
                        if *op != AssignOp::Set {
                            self.errors.push(
                                Diag::new(*span, "can't use this on a value of a dictionary: it might not be there")
                                    .hint("write it out: `d[key] = d[key].unwrap_or(0) + 1`"),
                            );
                            self.expr(value, Some(&tt));
                            return;
                        }
                    }
                }
                let vt = self.expr(value, Some(&tt));
                self.need_mutable(target, *span, "change");
                if *op == AssignOp::Set {
                    if !same(&tt, &vt) {
                        self.mismatch(value.span, &tt, &vt);
                    }
                } else {
                    let bop = match op {
                        AssignOp::Add => BinOp::Add,
                        AssignOp::Sub => BinOp::Sub,
                        AssignOp::Mul => BinOp::Mul,
                        AssignOp::Div => BinOp::Div,
                        _ => BinOp::Rem,
                    };
                    self.arith(bop, &tt, &vt, *span);
                }
            }
            Stmt::Expr(e) => {
                self.expr(e, None);
            }
            Stmt::If { cond, then, els } => {
                self.cond(cond, "`if`");
                self.block(then, true);
                if let Some(e) = els {
                    self.block(e, true);
                }
            }
            Stmt::While { cond, body } => {
                self.cond(cond, "`while`");
                self.loops += 1;
                self.block(body, true);
                self.loops -= 1;
            }
            Stmt::ForRange { var, start, end, body, span } => {
                for e in [&mut *start, &mut *end] {
                    let t = self.expr(e, Some(&Type::Int));
                    if !same(&t, &Type::Int) {
                        self.err(e.span, format!("a range needs `int` numbers, but this is `{}`", t));
                    }
                }
                self.scopes.push(HashMap::new());
                self.declare(var, Type::Int, false, *span);
                self.loops += 1;
                self.block(body, false);
                self.loops -= 1;
                self.scopes.pop();
            }
            Stmt::ForEach { var, second, iter, body, span } => {
                let t = self.expr(iter, None);
                let mut key = Type::Int; // the position in a list
                let elem = match t {
                    Type::Array(e) => *e,
                    Type::Dict(k, v) => {
                        if second.is_none() {
                            self.errors.push(
                                Diag::new(iter.span, "to loop over a dictionary, name the key and the value")
                                    .hint("`for key, value in d`, or `for key in d.keys()`"),
                            );
                        }
                        key = *k;
                        *v
                    }
                    Type::Error => {
                        key = Type::Error;
                        Type::Error
                    }
                    Type::Int => {
                        self.errors.push(
                            Diag::new(iter.span, "can't loop over a single `int`")
                                .hint("to count, use a range: `for i in 0..n`"),
                        );
                        Type::Error
                    }
                    Type::Str => {
                        self.errors.push(
                            Diag::new(iter.span, "can't loop over a `str` directly")
                                .hint("loop over its parts: `for word in split(text, \" \")`"),
                        );
                        Type::Error
                    }
                    other => {
                        self.err(iter.span, format!("can only loop over a list, but this is `{}`", other));
                        Type::Error
                    }
                };
                self.scopes.push(HashMap::new());
                // `_` for the one you don't need
                match second {
                    None => self.declare(var, elem, false, *span),
                    Some((n, s)) => {
                        if var != "_" {
                            self.declare(var, key, false, *span);
                        }
                        if n != "_" {
                            self.declare(n, elem, false, *s);
                        }
                    }
                }
                self.loops += 1;
                self.block(body, false);
                self.loops -= 1;
                self.scopes.pop();
            }
            Stmt::Return { value, span } => {
                let want = self.ret.clone();
                match value {
                    None => {
                        if want != Type::Void && want != Type::Error {
                            self.err(*span, format!("this function must return a `{}`", want));
                        }
                    }
                    Some(v) => {
                        let got = self.expr(v, Some(&want));
                        if want == Type::Void {
                            self.err(v.span, "this function doesn't return a value (add `-> type` to its signature)");
                        } else if !same(&want, &got) {
                            self.err(v.span, format!("this function returns `{}`, but this is `{}`", want, got));
                        }
                    }
                }
            }
            Stmt::Break(sp) | Stmt::Continue(sp) => {
                if self.loops == 0 {
                    self.err(*sp, "`break` and `continue` only work inside a loop");
                }
            }
            Stmt::Match { value, arms, span } => self.match_stmt(value, arms, *span),
        }
    }

    fn match_stmt(&mut self, value: &mut Expr, arms: &mut [Arm], span: Span) {
        let t = self.expr(value, None);
        // what each case binds, decided per arm
        let mut covered: HashSet<String> = HashSet::new();
        let mut wildcard = false;
        let all: Vec<String> = match &t {
            Type::Enum(n, _) => self.enums[n].iter().map(|(v, _)| v.clone()).collect(),
            Type::Maybe(_) => vec!["some".into(), "none".into()],
            Type::Result(_) => vec!["ok".into(), "err".into()],
            // numbers and text can't all be listed: `_` is required
            Type::Int | Type::Str => vec!["_".into()],
            Type::Error => vec![],
            other => {
                self.errors.push(
                    Diag::new(value.span, format!("can't `match` on a `{}`", other))
                        .hint("`match` works on enums, `?` and `!` values, `int` and `str`; use `if` for others"),
                );
                vec![]
            }
        };
        for arm in arms.iter_mut() {
            if wildcard {
                self.err(arm.span, "this case is never reached: `_` above already matches everything");
            }
            let mut binds: Vec<(String, Type, Span)> = Vec::new();
            let key: Option<String> = match (&arm.pattern, &t) {
                (_, Type::Error) => None,
                (Pattern::Wildcard, _) => {
                    wildcard = true;
                    None
                }
                (Pattern::NoneLit, Type::Maybe(_)) => Some("none".into()),
                (Pattern::Int(v), Type::Int) => Some(format!("{}", v)),
                (Pattern::Str(v), Type::Str) => Some(format!("{:?}", v)),
                (Pattern::Int(_), _) | (Pattern::Str(_), _) => {
                    self.err(arm.span, format!("this case doesn't fit a `{}`", t));
                    None
                }
                (_, Type::Int) | (_, Type::Str) => {
                    self.err(arm.span, format!("a `{}` is matched with values like `1 =>` or `\"yes\" =>`, and `_`", t));
                    None
                }
                (Pattern::Case { qual: None, name, binds: b }, Type::Result(inner)) if name == "ok" || name == "err" => {
                    let want = if name == "ok" { (**inner).clone() } else { Type::Str };
                    match b {
                        Some(b) if b.len() == 1 && want != Type::Void => binds.push((b[0].0.clone(), want, b[0].1)),
                        None if want == Type::Void => {}
                        _ if want == Type::Void => self.err(arm.span, "this result holds no value: write just `ok`"),
                        _ => self.err(arm.span, format!("write `{}(name)` to get the value out", name)),
                    }
                    Some(name.clone())
                }
                (_, Type::Result(_)) => {
                    self.err(arm.span, "a `!` value is matched with `ok(x)` and `err(message)`");
                    None
                }
                (Pattern::Case { qual: None, name, binds: b }, Type::Maybe(inner)) if name == "some" => {
                    match b {
                        Some(b) if b.len() == 1 => binds.push((b[0].0.clone(), (**inner).clone(), b[0].1)),
                        _ => self.err(arm.span, "write `some(name)` to get the value out"),
                    }
                    Some("some".into())
                }
                (Pattern::Case { qual, name, binds: b }, Type::Enum(en, targs)) => {
                    if let Some(q) = qual {
                        if q != en {
                            self.err(arm.span, format!("this is a `{}`, not a `{}`", en, q));
                        }
                    }
                    match self.enums[en].iter().find(|(v, _)| v == name).cloned() {
                        None => {
                            self.err(arm.span, format!("`{}` has no variant `{}`", en, name));
                            None
                        }
                        Some((_, payload)) => {
                            let given = b.as_ref().map(|b| b.len()).unwrap_or(0);
                            if given != payload.len() {
                                let d = Diag::new(arm.span, format!("`{}` holds {} value(s), but the case names {}", name, payload.len(), given));
                                self.errors.push(if payload.is_empty() {
                                    d.hint(format!("write just `{}`", name))
                                } else {
                                    d.hint("use `_` for values you don't need")
                                });
                            } else if let Some(b) = b {
                                let tb = self.bindings(en, targs);
                                for ((bn, bs), pt) in b.iter().zip(payload) {
                                    binds.push((bn.clone(), subst(&pt, &tb), *bs));
                                }
                            }
                            Some(name.clone())
                        }
                    }
                }
                (_, Type::Maybe(_)) => {
                    self.err(arm.span, "a `?` value is matched with `some(x)` and `none`");
                    None
                }
                (_, Type::Enum(en, _)) => {
                    let en = en.clone();
                    self.err(arm.span, format!("`none` isn't a variant of `{}`", en));
                    None
                }
                _ => None,
            };
            if let Some(k) = key {
                if !covered.insert(k.clone()) {
                    self.err(arm.span, format!("`{}` is already handled above", k));
                }
            }
            self.scopes.push(HashMap::new());
            for (n, ty, s) in binds {
                if n != "_" {
                    self.declare(&n, ty, false, s);
                }
            }
            self.block(&mut arm.body, false);
            self.scopes.pop();
        }
        if !wildcard && all == ["_"] {
            self.errors.push(
                Diag::new(span, format!("a `match` on a `{}` needs a `_ => {{ }}` case for every other value", t))
            );
        } else if !wildcard && !all.is_empty() {
            let missing: Vec<String> = all.iter().filter(|v| !covered.contains(*v)).map(|v| format!("`{}`", v)).collect();
            if !missing.is_empty() {
                self.errors.push(
                    Diag::new(span, format!("this `match` doesn't handle {}", missing.join(", ")))
                        .hint("add those cases, or `_ => { }` for everything else"),
                );
            }
        }
    }

    fn mismatch(&mut self, span: Span, want: &Type, got: &Type) {
        let mut d = Diag::new(span, format!("expected `{}`, but this is `{}`", want, got));
        if let Type::Maybe(inner) = want {
            if same(inner, got) {
                d = d.hint("wrap it: `some(value)`");
            }
        }
        if let Type::Maybe(inner) = got {
            if same(inner, want) {
                d = d.hint("this might be `none`; use `match`, `unwrap_or(value, default)` or `value?`");
            }
        }
        if let Type::Result(inner) = want {
            if same(inner, got) {
                d = d.hint("wrap it: `ok(value)`");
            }
        }
        if let Type::Result(inner) = got {
            if same(inner, want) {
                d = d.hint("this might be an error; use `match`, `unwrap_or(value, default)` or `value?`");
            }
        }
        self.errors.push(d);
    }

    fn cond(&mut self, e: &mut Expr, what: &str) {
        let t = self.expr(e, Some(&Type::Bool));
        if !same(&t, &Type::Bool) {
            let mut d = Diag::new(e.span, format!("{} needs a `bool`, but this is `{}`", what, t));
            if t == Type::Int {
                d = d.hint("compare it, like `x != 0`");
            }
            self.errors.push(d);
        }
    }

    /// Type of `l op r` for arithmetic; reports a mismatch.
    fn arith(&mut self, op: BinOp, l: &Type, r: &Type, span: Span) -> Type {
        if *l == Type::Error || *r == Type::Error {
            return Type::Error;
        }
        match (l, r) {
            (Type::Int, Type::Int) => Type::Int,
            (Type::Float, Type::Float) if op != BinOp::Rem => Type::Float,
            (Type::Str, Type::Str) if op == BinOp::Add => Type::Str,
            (Type::Int, Type::Float) | (Type::Float, Type::Int) => {
                self.errors.push(
                    Diag::new(span, format!("can't use `{}` on an `int` and a `float`", op.symbol()))
                        .hint("convert one: `to_float(n)` or `to_int(x)`"),
                );
                Type::Error
            }
            (Type::Str, _) | (_, Type::Str) if op == BinOp::Add => {
                self.errors.push(
                    Diag::new(span, format!("can't add `{}` and `{}`", l, r))
                        .hint("put the value in the string instead: \"total: {n}\""),
                );
                Type::Error
            }
            _ => {
                self.err(span, format!("can't use `{}` on `{}` and `{}`", op.symbol(), l, r));
                Type::Error
            }
        }
    }

    fn expr(&mut self, e: &mut Expr, expected: Option<&Type>) -> Type {
        // a value a function is called on, or a default value, may have
        // been checked already: once is enough
        if e.ty != Type::Unknown {
            return e.ty.clone();
        }
        let t = self.expr_inner(e, expected);
        e.ty = t.clone();
        t
    }

    /// What the type names of the type `n` stand for in `n<args>`.
    fn bindings(&self, n: &str, args: &[Type]) -> HashMap<String, Type> {
        self.types.get(n).map(|i| i.tparams.iter().map(|p| p.name.clone()).zip(args.iter().cloned()).collect()).unwrap_or_default()
    }

    /// Check values against types that may hold type names, learning what
    /// those are (0.13): first from the values, then from `ret` and what's
    /// expected here, last the values that need to be told their type.
    fn fit(
        &mut self,
        values: &mut [(&mut Expr, Type)],
        b: &mut HashMap<String, Type>,
        ret: &Type,
        expected: Option<&Type>,
        wrong: &mut dyn FnMut(&mut Checker, usize, Span, &Type, &Type),
    ) {
        for late in [false, true] {
            for (i, (v, p)) in values.iter_mut().enumerate() {
                let done = v.ty != Type::Unknown;
                if done || (!late && needs_context(v) && !known(p, b)) {
                    continue;
                }
                let want = known(p, b).then(|| subst(p, b));
                let got = self.expr(v, want.as_ref());
                if got == Type::Void {
                    self.err(v.span, "this doesn't produce a value");
                    v.ty = Type::Error;
                    continue;
                }
                learn(p, &got, b);
                let want = subst(p, b);
                if known(p, b) && !same(&want, &got) || !known(p, b) && !fits_shape(p, &got) {
                    wrong(self, i, v.span, &want, &got);
                }
            }
            if let (false, Some(e)) = (late, expected) {
                learn(ret, e, b);
            }
        }
    }

    /// The types learned, in order; reports the ones still not known.
    fn learned(&mut self, what: &str, ps: &[TypeParam], b: &HashMap<String, Type>, span: Span, before: usize) -> Vec<Type> {
        let mut out = Vec::new();
        for p in ps {
            match b.get(&p.name) {
                Some(t) => out.push(t.clone()),
                None => {
                    if self.errors.len() == before {
                        self.errors.push(
                            Diag::new(span, format!("can't tell what type `{}` is for `{}` here", p.name, what))
                                .hint("write the type of the variable: `var s: Stack<int> = ...`"),
                        );
                    }
                    out.push(Type::Error);
                }
            }
        }
        if !out.contains(&Type::Error) {
            self.check_limits(what, ps, &out, span);
        }
        out
    }

    /// Types written after a name (`Stack<int>`) as bindings for `n`.
    fn given_types(&mut self, n: &str, given: &[TypeExpr], span: Span) -> HashMap<String, Type> {
        if given.is_empty() {
            return HashMap::new();
        }
        match self.resolve(&TypeExpr::Generic(n.to_string(), given.to_vec(), span)) {
            Type::Struct(_, a) | Type::Enum(_, a) => self.bindings(n, &a),
            // already reported: matches anything
            _ => {
                let ps = self.types.get(n).map(|i| i.tparams.clone()).unwrap_or_default();
                ps.into_iter().map(|p| (p.name, Type::Error)).collect()
            }
        }
    }

    fn plain_enum(&self, n: &str) -> bool {
        self.enums.get(n).is_some_and(|vs| vs.iter().all(|(_, p)| p.is_empty()))
    }

    fn expr_inner(&mut self, e: &mut Expr, expected: Option<&Type>) -> Type {
        let span = e.span;
        if let ExprKind::Call(name, args) = &mut e.kind {
            // `team.add(...)` on a value, unless `team` is a module with
            // that function (what it meant before 0.13)
            if let Some((v, f)) = name.split_once('.') {
                let module = self.mod_names.iter().position(|m| m == v).is_some_and(|mi| {
                    mi != 0 && self.uses[self.cur].contains(&mi) && self.fns.contains_key(&canonical(v, f))
                });
                if !module && self.lookup(v).is_some() {
                    let on = Expr::new(ExprKind::Var(v.to_string()), span);
                    e.kind = ExprKind::Method(Box::new(on), f.to_string(), std::mem::take(args));
                }
            }
        }
        if matches!(e.kind, ExprKind::Method(..) | ExprKind::TypeCall(..)) {
            return self.method(e, expected);
        }
        let given = std::mem::take(&mut e.given);
        match &mut e.kind {
            ExprKind::Method(..) | ExprKind::TypeCall(..) => unreachable!("handled above"),
            ExprKind::Named(n, x) => {
                self.expr(x, None);
                let d = Diag::new(span, format!("`{}:` isn't expected here", n));
                self.errors.push(d.hint("values get names only in calls to functions written in NexaLang"));
                Type::Error
            }
            ExprKind::Dict(items) => {
                let (mut k, mut v) = match expected {
                    Some(Type::Dict(k, v)) => (Some((**k).clone()), Some((**v).clone())),
                    _ => (None, None),
                };
                if items.is_empty() {
                    return match (k, v) {
                        (Some(k), Some(v)) => Type::Dict(Box::new(k), Box::new(v)),
                        _ => {
                            self.errors.push(
                                Diag::new(span, "can't tell what type this empty dictionary holds")
                                    .hint("write the type: `var ages: {str: int} = {}`"),
                            );
                            Type::Error
                        }
                    };
                }
                for (ke, ve) in items.iter_mut() {
                    for (x, want, what) in [(ke, &mut k, "key"), (ve, &mut v, "value")] {
                        let t = self.expr(x, want.as_ref());
                        if t == Type::Void {
                            self.err(x.span, "this doesn't produce a value");
                            continue;
                        }
                        match want {
                            None => *want = Some(t),
                            Some(w) if !same(w, &t) => {
                                self.err(x.span, format!("every {} in a dictionary has the same type: expected `{}`, but this is `{}`", what, w, t))
                            }
                            _ => {}
                        }
                    }
                }
                self.dict_type(k.unwrap_or(Type::Error), v.unwrap_or(Type::Error), span)
            }
            ExprKind::Int(_) => Type::Int,
            ExprKind::Float(_) => Type::Float,
            ExprKind::Bool(_) => Type::Bool,
            ExprKind::Str(pieces) => {
                for p in pieces.iter_mut() {
                    if let StrPiece::Expr(x) = p {
                        let t = self.expr(x, None);
                        if !self.can(&t, Limit::Text) {
                            let d = Diag::new(x.span, format!("a `{}` can't be put in a string", t));
                            self.errors.push(match &t {
                                Type::Param(n) => d.hint(format!("add the limit: `<{}: Text>`", n)),
                                Type::Maybe(_) => d.hint("it might be `none`; use `match` or `.unwrap_or(...)` first"),
                                _ => d,
                            });
                        }
                    }
                }
                Type::Str
            }
            ExprKind::Try(x) => {
                let t = self.expr(x, None);
                let ret = self.ret.clone();
                match (&t, &ret) {
                    (Type::Error, _) => Type::Error,
                    (Type::Maybe(i), Type::Maybe(_)) | (Type::Result(i), Type::Result(_)) => (**i).clone(),
                    (Type::Maybe(_), _) | (Type::Result(_), _) => {
                        let (kind, need) = if matches!(t, Type::Maybe(_)) { ("`none`", "a `?` value") } else { ("the error", "a `!` value") };
                        let d = Diag::new(span, format!("`?` passes {} on to the caller, so this function must return {}", kind, need));
                        self.errors.push(if self.ret == Type::Void && self.cur == 0 {
                            d.hint("use `match` here, or make it `fn main() -> !void`")
                        } else {
                            d.hint("use `match` here instead")
                        });
                        Type::Error
                    }
                    _ => {
                        self.err(span, format!("`?` works on `?` and `!` values, not on a `{}`", t));
                        Type::Error
                    }
                }
            }
            ExprKind::NoneLit => match expected {
                Some(t @ Type::Maybe(_)) => t.clone(),
                _ => {
                    self.errors.push(
                        Diag::new(span, "can't tell what type this `none` is")
                            .hint("write the type: `var found: ?int = none`"),
                    );
                    Type::Error
                }
            },
            ExprKind::Var(n) => match self.lookup(n) {
                Some(v) => v.ty.clone(),
                None => {
                    let n = n.clone();
                    let d = Diag::new(span, format!("unknown name `{}`", n));
                    self.errors.push(if self.fns.contains_key(&n) {
                        d.hint(format!("`{}` is a function; call it with `{}(...)`", n, n))
                    } else if self.enums.contains_key(&n) {
                        d.hint(format!("pick a variant: `{}.Name`", n))
                    } else {
                        d
                    });
                    Type::Error
                }
            },
            ExprKind::Variant(en, vn, args) => {
                if !self.visible(&en.clone(), span) {
                    return Type::Error;
                }
                let def = match self.enums.get(en.as_str()) {
                    Some(d) => d.clone(),
                    None => {
                        let msg = if self.structs.contains_key(en.as_str()) {
                            format!("`{}` is a struct, not an enum", en)
                        } else {
                            format!("unknown enum `{}`", en)
                        };
                        self.err(span, msg);
                        for a in args.iter_mut().flatten() {
                            self.expr(a, None);
                        }
                        return Type::Error;
                    }
                };
                let Some((_, payload)) = def.iter().find(|(v, _)| v == vn) else {
                    let (en, vn) = (en.clone(), vn.clone());
                    self.err(span, format!("`{}` has no variant `{}`", en, vn));
                    for a in args.iter_mut().flatten() {
                        self.expr(a, None);
                    }
                    return Type::Error;
                };
                let payload = payload.clone();
                match args {
                    None if !payload.is_empty() => {
                        self.err(span, format!("`{}.{}` needs {} value(s): `{}.{}(...)`", en, vn, payload.len(), en, vn));
                    }
                    Some(_) if payload.is_empty() => {
                        self.errors.push(
                            Diag::new(span, format!("`{}.{}` holds no values", en, vn)).hint(format!("write `{}.{}`", en, vn)),
                        );
                    }
                    Some(a) if a.len() != payload.len() => {
                        self.err(span, format!("`{}.{}` holds {} value(s), but {} were given", en, vn, payload.len(), a.len()));
                    }
                    _ => {}
                }
                let ps = self.types[en.as_str()].tparams.clone();
                let before = self.errors.len();
                let mut b = self.given_types(en, &given, span);
                let made = Type::Enum(en.clone(), ps.iter().map(|p| Type::Param(p.name.clone())).collect());
                if let Some(x) = expected {
                    learn(&made, x, &mut b);
                }
                let mut values = Vec::new();
                for (i, x) in args.iter_mut().flatten().enumerate() {
                    match payload.get(i) {
                        Some(p) => values.push((x, p.clone())),
                        None => {
                            self.expr(x, None);
                        }
                    }
                }
                self.fit(&mut values, &mut b, &made, expected, &mut |c, _, s, w, g| c.mismatch(s, w, g));
                let targs = self.learned(en, &ps, &b, span, before);
                Type::Enum(en.clone(), targs)
            }
            ExprKind::Unary(op, x) => {
                let op = *op;
                let t = self.expr(x, None);
                match (op, &t) {
                    (_, Type::Error) => Type::Error,
                    (UnOp::Neg, Type::Int) | (UnOp::Neg, Type::Float) => t,
                    (UnOp::Not, Type::Bool) => Type::Bool,
                    (UnOp::Neg, _) => {
                        self.err(span, format!("can't make a `{}` negative", t));
                        Type::Error
                    }
                    (UnOp::Not, _) => {
                        self.err(span, format!("`not` needs a `bool`, but this is `{}`", t));
                        Type::Error
                    }
                }
            }
            ExprKind::Binary(op, l, r) => {
                let op = *op;
                match op {
                    BinOp::And | BinOp::Or => {
                        for x in [&mut **l, &mut **r] {
                            let t = self.expr(x, Some(&Type::Bool));
                            if !same(&t, &Type::Bool) {
                                self.err(x.span, format!("`{}` needs `bool` on both sides, but this is `{}`", op.symbol(), t));
                            }
                        }
                        Type::Bool
                    }
                    BinOp::Eq | BinOp::Ne | BinOp::Lt | BinOp::Le | BinOp::Gt | BinOp::Ge => {
                        let lt = self.expr(l, None);
                        let rt = self.expr(r, Some(&lt));
                        if lt == Type::Error || rt == Type::Error {
                            return Type::Bool;
                        }
                        if lt != rt {
                            let mut d = Diag::new(span, format!("can't compare `{}` with `{}`", lt, rt));
                            if matches!((&lt, &rt), (Type::Int, Type::Float) | (Type::Float, Type::Int)) {
                                d = d.hint("convert one: `to_float(n)`");
                            }
                            self.errors.push(d);
                        } else {
                            let ordered = matches!(op, BinOp::Lt | BinOp::Le | BinOp::Gt | BinOp::Ge);
                            let ok = self.can(&lt, if ordered { Limit::Ordered } else { Limit::Equal });
                            if let (false, Type::Param(n)) = (ok, &lt) {
                                self.errors.push(
                                    Diag::new(span, format!("`{}` can be any type, so `{}` can't be used on it", n, op.symbol()))
                                        .hint(format!("add the limit: `<{}: {}>`", n, if ordered { "Ordered" } else { "Equal" })),
                                );
                            } else if !ok {
                                let mut d = Diag::new(span, format!("`{}` can't be used on `{}`", op.symbol(), lt));
                                if matches!(lt, Type::Enum(..) | Type::Maybe(_)) && !ordered {
                                    d = d.hint("use `match` to look inside it");
                                }
                                self.errors.push(d);
                            }
                        }
                        Type::Bool
                    }
                    _ => {
                        let lt = self.expr(l, expected);
                        let rt = self.expr(r, Some(&lt));
                        self.arith(op, &lt, &rt, span)
                    }
                }
            }
            ExprKind::Field(b, f) => {
                let bt = self.expr(b, None);
                match &bt {
                    Type::Error => Type::Error,
                    Type::Struct(sn, sa) => {
                        let found = self.structs.get(sn).and_then(|fs| fs.iter().find(|(n, _)| n == f)).map(|(_, t)| t.clone());
                        match found {
                            Some(t) if sa.is_empty() => t,
                            Some(t) => subst(&t, &self.bindings(sn, sa)),
                            None => {
                                let f = f.clone();
                                let d = Diag::new(span, format!("`{}` has no field `{}`", bt, f));
                                self.errors.push(if self.method_key(&bt, &f).is_some() {
                                    d.hint(format!("`{}` is a function; call it with `.{}(...)`", f, f))
                                } else {
                                    d
                                });
                                Type::Error
                            }
                        }
                    }
                    _ => {
                        let mut d = Diag::new(span, format!("a `{}` has no fields", bt));
                        if f == "len" || f == "length" {
                            d = d.hint("use `len(x)`");
                        }
                        self.errors.push(d);
                        Type::Error
                    }
                }
            }
            ExprKind::Index(b, i) => {
                let bt = self.expr(b, None);
                if let Type::Dict(k, v) = &bt {
                    let it = self.expr(i, Some(k));
                    if !same(k, &it) {
                        self.err(i.span, format!("the keys of this dictionary are `{}`, but this is `{}`", k, it));
                    }
                    // the value might not be there
                    return Type::Maybe(v.clone());
                }
                let it = self.expr(i, Some(&Type::Int));
                if !same(&it, &Type::Int) {
                    self.err(i.span, format!("a list position must be an `int`, but this is `{}`", it));
                }
                match bt {
                    Type::Array(t) => *t,
                    Type::Error => Type::Error,
                    Type::Str => {
                        self.errors.push(
                            Diag::new(span, "strings can't be indexed").hint("use `slice(text, start, end)`"),
                        );
                        Type::Error
                    }
                    other => {
                        self.err(span, format!("can't index into a `{}`", other));
                        Type::Error
                    }
                }
            }
            ExprKind::Array(items) => {
                let want_elem = match expected {
                    Some(Type::Array(t)) => Some((**t).clone()),
                    _ => None,
                };
                if items.is_empty() {
                    return match want_elem {
                        Some(t) => Type::Array(Box::new(t)),
                        None => {
                            self.errors.push(
                                Diag::new(span, "can't tell what type this empty list holds")
                                    .hint("write the type: `var items: [int] = []`"),
                            );
                            Type::Error
                        }
                    };
                }
                let mut elem = want_elem;
                for it in items.iter_mut() {
                    let t = self.expr(it, elem.as_ref());
                    if t == Type::Void {
                        self.err(it.span, "this doesn't produce a value");
                        continue;
                    }
                    match &elem {
                        None => elem = Some(t),
                        Some(w) => {
                            if !same(w, &t) {
                                self.err(it.span, format!("every item in a list has the same type: expected `{}`, but this is `{}`", w, t));
                            }
                        }
                    }
                }
                Type::Array(Box::new(elem.unwrap_or(Type::Error)))
            }
            ExprKind::StructLit(name, fields) => {
                if !self.visible(&name.clone(), span) {
                    return Type::Error;
                }
                let def = match self.structs.get(name.as_str()) {
                    Some(d) => d.clone(),
                    None => {
                        let n = name.clone();
                        let msg = if self.enums.contains_key(&n) {
                            format!("`{}` is an enum; make one with `{}.Variant`", n, n)
                        } else {
                            format!("unknown struct `{}`", n)
                        };
                        self.err(span, msg);
                        for (_, v, _) in fields.iter_mut() {
                            self.expr(v, None);
                        }
                        return Type::Error;
                    }
                };
                let ps = self.types[name.as_str()].tparams.clone();
                let before = self.errors.len();
                let mut b = self.given_types(name, &given, span);
                let made = Type::Struct(name.clone(), ps.iter().map(|p| Type::Param(p.name.clone())).collect());
                if let Some(x) = expected {
                    learn(&made, x, &mut b);
                }
                let mut seen = HashSet::new();
                let mut values = Vec::new();
                let mut names = Vec::new();
                for (fname, v, fspan) in fields.iter_mut() {
                    if !seen.insert(fname.clone()) {
                        self.err(*fspan, format!("field `{}` is given twice", fname));
                    }
                    match def.iter().find(|(n, _)| n == fname) {
                        None => {
                            self.expr(v, None);
                            self.err(*fspan, format!("`{}` has no field `{}`", name, fname));
                        }
                        Some((_, t)) => {
                            values.push((v, t.clone()));
                            names.push(fname.clone());
                        }
                    }
                }
                self.fit(&mut values, &mut b, &made, expected, &mut |c, i, s, w, g| {
                    c.err(s, format!("field `{}` is `{}`, but this is `{}`", names[i], w, g))
                });
                // fields that aren't given and have a default value (0.13)
                let mut missing = Vec::new();
                for (n, _) in def.iter().filter(|(n, _)| !seen.contains(n)) {
                    match self.defaults.get(&(name.clone(), n.clone())) {
                        Some(d) => {
                            let mut d = d.clone();
                            fill_types(&mut d, &b);
                            fields.push((n.clone(), d, span));
                        }
                        None => missing.push(format!("`{}`", n)),
                    }
                }
                if !missing.is_empty() {
                    self.err(span, format!("missing field(s) {} for `{}`", missing.join(", "), name));
                }
                let targs = self.learned(name, &ps, &b, span, before);
                Type::Struct(name.clone(), targs)
            }
            ExprKind::Call(name, args) => {
                let n = name.clone();
                self.last_call = None;
                let t = self.call(&n, args, span, expected);
                // user functions get their canonical name (`module.f`)
                if let Some((k, targs)) = self.last_call.take() {
                    *name = k;
                    e.targs = targs;
                }
                t
            }
        }
    }

    /// The function `f` of the type of this value, if it has one.
    fn method_key(&self, t: &Type, f: &str) -> Option<String> {
        let (Type::Struct(n, _) | Type::Enum(n, _)) = t else { return None };
        let key = canonical(&self.mod_names[self.types.get(n)?.module], &format!("{}::{}", n, f));
        self.fns.contains_key(&key).then_some(key)
    }

    /// `value.f(args)` and `Type.f(args)` (0.13): found by the type, then
    /// turned into a plain `Call` with the value as its first argument.
    fn method(&mut self, e: &mut Expr, expected: Option<&Type>) -> Type {
        let span = e.span;
        let kind = std::mem::replace(&mut e.kind, ExprKind::NoneLit);
        let given = std::mem::take(&mut e.given);
        let fail = |c: &mut Checker, mut args: Vec<Expr>, d: Option<Diag>| {
            for a in args.iter_mut() {
                let v = if let ExprKind::Named(_, v) = &mut a.kind { v } else { a };
                c.expr(v, None);
            }
            c.errors.extend(d);
            Type::Error
        };
        let (key, mut args, b, what) = match kind {
            ExprKind::TypeCall(tn, f, args) => {
                if !self.types.contains_key(&tn) {
                    let d = Diag::new(span, format!("unknown type `{}`", tn));
                    return fail(self, args, Some(d));
                }
                if !self.visible(&tn, span) {
                    return fail(self, args, None);
                }
                let t = Type::Struct(tn.clone(), vec![]);
                let Some(key) = self.method_key(&t, &f) else {
                    let d = Diag::new(span, format!("`{}` has no function `{}`", tn, f));
                    return fail(self, args, Some(d));
                };
                if self.fns[&key].has_self {
                    let d = Diag::new(span, format!("the function `{}` is called on a value of `{}`, not on the type", f, tn))
                        .hint(format!("write `value.{}(...)`", f));
                    return fail(self, args, Some(d));
                }
                let b = self.given_types(&tn, &given, span);
                (key, args, b, format!("{}.{}", tn, f))
            }
            ExprKind::Method(mut on, f, mut args) => {
                let t = self.expr(&mut on, None);
                if t == Type::Error {
                    return fail(self, args, None);
                }
                if let Some(name) = builtin_method(&t, &f) {
                    if changes_first(&name) && root_var(&on).is_none() {
                        let d = Diag::new(on.span, format!("can't `{}` to this: it isn't a variable", f));
                        return fail(self, args, Some(d));
                    }
                    args.insert(0, *on);
                    let r = self.call(&name, &mut args, span, expected);
                    e.kind = ExprKind::Call(name, args);
                    return r;
                }
                let Some(key) = self.method_key(&t, &f) else {
                    let mut d = Diag::new(span, format!("a `{}` has no function `{}`", t, f));
                    if self.fns.contains_key(&canonical(&self.mod_names[self.cur], &f)) {
                        d = d.hint(format!("write `{}(value)`: it isn't inside the type", f));
                    } else if matches!(f.as_str(), "length" | "size" | "count") {
                        d = d.hint("use `.len()`");
                    } else if matches!((f.as_str(), &t), ("append" | "add", Type::Array(_))) {
                        d = d.hint("use `.push(value)`");
                    } else if matches!((f.as_str(), &t), ("get", Type::Dict(..))) {
                        d = d.hint("use `d[key]`");
                    }
                    return fail(self, args, Some(d));
                };
                let info = &self.fns[&key];
                if !info.has_self {
                    let d = Diag::new(span, format!("the function `{}` belongs to the type, not to a value", f))
                        .hint(format!("write `{}.{}(...)`, or give it `self` as its first parameter", t, f));
                    return fail(self, args, Some(d));
                }
                if info.sig.changes_self {
                    self.need_mutable(&on, span, &format!("call `{}` on", f));
                }
                args.insert(0, *on);
                (key, args, HashMap::new(), f)
            }
            _ => unreachable!(),
        };
        let info = &self.fns[&key];
        if !info.public && info.module != self.cur {
            let m = self.where_is(info.module);
            self.errors.push(Diag::new(span, format!("`{}` is private to {}", what, m)).hint("mark it `pub` there to share it"));
        }
        let r = self.user_call(&key, &what, &mut args, span, expected, b);
        if let Some((k, targs)) = self.last_call.take() {
            e.kind = ExprKind::Call(k, args);
            e.targs = targs;
        }
        r
    }

    /// Put values with names and default values in their places (0.13).
    /// Returns false (after reporting) when they don't fit.
    fn place_args(&mut self, key: &str, what: &str, args: &mut Vec<Expr>, span: Span) -> bool {
        let info = &self.fns[key];
        let params = info.params.clone();
        let hidden = usize::from(info.has_self);
        let plain = !params.iter().any(|p| p.default.is_some()) && !args.iter().any(|a| matches!(a.kind, ExprKind::Named(..)));
        if plain || args.len() > params.len() {
            if args.len() != params.len() {
                self.err(
                    span,
                    format!("`{}` takes {} value(s), but {} were given", what, params.len() - hidden, args.len().saturating_sub(hidden)),
                );
                return false;
            }
            return true;
        }
        let mut out: Vec<Expr> = Vec::new();
        let mut given = std::mem::take(args).into_iter().peekable();
        let mut ok = true;
        for p in &params {
            let here = match given.peek() {
                None => false,
                Some(Expr { kind: ExprKind::Named(n, _), .. }) => *n == p.name,
                Some(_) => true,
            };
            if here {
                let a = given.next().unwrap();
                out.push(match a.kind {
                    ExprKind::Named(_, v) => *v,
                    _ => a,
                });
            } else if let Some(d) = &p.default {
                out.push(d.clone());
            } else {
                // given further on, it's an order mistake (reported below)
                let later = |a: &Expr| matches!(&a.kind, ExprKind::Named(n, _) if *n == p.name);
                if !given.clone().any(|a| later(&a)) {
                    self.err(span, format!("`{}` needs a value for `{}`", what, p.name));
                    ok = false;
                }
                break;
            }
        }
        for a in given {
            if let (true, ExprKind::Named(n, _)) = (ok, &a.kind) {
                let d = Diag::new(a.span, if params.iter().any(|p| p.name == *n) {
                    format!("the value `{}:` is in the wrong place or given twice", n)
                } else {
                    format!("`{}` takes no value named `{}`", what, n)
                });
                let names: Vec<&str> = params.iter().skip(hidden).map(|p| p.name.as_str()).collect();
                self.errors.push(d.hint(format!("the order is: {}", names.join(", "))));
                ok = false;
            }
            out.push(a);
        }
        *args = out;
        ok
    }

    /// A call to a function written in NexaLang, found already.
    fn user_call(
        &mut self,
        key: &str,
        what: &str,
        args: &mut Vec<Expr>,
        span: Span,
        expected: Option<&Type>,
        mut b: HashMap<String, Type>,
    ) -> Type {
        let sig = self.fns[key].sig.clone();
        let ps = self.fns[key].tparams.clone();
        let before = self.errors.len();
        if !self.place_args(key, what, args, span) {
            for (i, a) in args.iter_mut().enumerate() {
                let v = if let ExprKind::Named(_, v) = &mut a.kind { v } else { a };
                if v.ty == Type::Unknown {
                    let want = sig.params.get(i).filter(|_| ps.is_empty());
                    self.expr(v, want);
                }
            }
            self.last_call = Some((key.to_string(), vec![]));
            return if ps.is_empty() { sig.ret } else { Type::Error };
        }
        // values filled in from defaults were checked where they're written
        let mut values = Vec::new();
        let mut filled = Vec::new();
        let on_value = self.fns[key].has_self;
        for (i, (a, p)) in args.iter_mut().zip(&sig.params).enumerate() {
            if a.ty == Type::Unknown {
                values.push((a, p.clone()));
            } else if i == 0 && on_value {
                // the value it's called on, checked by `method`
                learn(p, &a.ty, &mut b);
            } else {
                filled.push(a);
            }
        }
        self.fit(&mut values, &mut b, &sig.ret, expected, &mut |c, _, s, w, g| c.mismatch(s, w, g));
        for a in filled {
            fill_types(a, &b);
        }
        let targs = self.learned(what, &ps, &b, span, before);
        // set last, after the arguments (which may hold calls of their own)
        self.last_call = Some((key.to_string(), targs));
        subst(&sig.ret, &b)
    }

    /// Canonical key for a call to `name` (`f` or `module.f`) from the
    /// current module. Reports and returns Err when it can't be called.
    fn resolve_fn(&mut self, name: &str, span: Span) -> Result<String, ()> {
        let Some((m, f)) = name.split_once('.') else {
            return Ok(canonical(&self.mod_names[self.cur], name));
        };
        let Some(mi) = self.mod_names.iter().position(|x| x == m) else {
            self.errors.push(
                Diag::new(span, format!("module `{}` isn't used here", m))
                    .hint(format!("add `use {}` at the top (it loads {}.nx from this folder, or a standard module)", m, m)),
            );
            return Err(());
        };
        if mi == 0 || !self.uses[self.cur].contains(&mi) {
            self.errors.push(Diag::new(span, format!("module `{}` isn't used here", m)).hint(format!("add `use {}` at the top", m)));
            return Err(());
        }
        let key = canonical(m, f);
        match self.fns.get(&key) {
            None => {
                self.err(span, format!("module `{}` has no function `{}`", m, f));
                Err(())
            }
            Some(info) if !info.public && info.module != self.cur => {
                self.errors.push(Diag::new(span, format!("`{}` is private to module `{}`", f, m)).hint("mark it `pub` there to share it"));
                Err(())
            }
            Some(_) => Ok(key),
        }
    }

    fn call(&mut self, name: &str, args: &mut Vec<Expr>, span: Span, expected: Option<&Type>) -> Type {
        let arity = |c: &mut Checker, n: usize| -> bool {
            if args.len() != n {
                c.err(span, format!("`{}` takes {} value(s), but {} were given", name, n, args.len()));
                false
            } else {
                true
            }
        };
        if name.starts_with("__") && !self.is_std[self.cur] {
            self.err(span, format!("`{}` is for the standard modules only", name));
            for a in args.iter_mut() {
                self.expr(a, None);
            }
            return Type::Error;
        }
        if let Some((params, ret)) = fixed_builtin(name) {
            if arity(self, params.len()) {
                for (a, p) in args.iter_mut().zip(&params) {
                    let t = self.expr(a, Some(p));
                    if !same(&t, p) {
                        self.err(a.span, format!("`{}` needs a `{}` here, but this is `{}`", name, p, t));
                    }
                }
            }
            return ret;
        }
        match name {
            "print" | "to_str" => {
                if name == "print" && args.len() > 1 {
                    self.errors.push(
                        Diag::new(span, format!("`print` takes 1 value, but {} were given", args.len()))
                            .hint("put them all in one text: print(\"My name is {name}\")"),
                    );
                    for a in args.iter_mut() {
                        self.expr(a, None);
                    }
                    return Type::Void;
                }
                if !arity(self, 1) {
                    return if name == "print" { Type::Void } else { Type::Error };
                }
                let t = self.expr(&mut args[0], None);
                if !self.can(&t, Limit::Text) {
                    let mut d = Diag::new(args[0].span, format!("a `{}` can't be turned into text", t));
                    if matches!(t, Type::Maybe(_)) {
                        d = d.hint("it might be `none`; use `match` or `unwrap_or` first");
                    } else if let Type::Param(n) = &t {
                        d = d.hint(format!("add the limit: `<{}: Text>`", n));
                    }
                    self.errors.push(d);
                }
                if name == "print" { Type::Void } else { Type::Str }
            }
            "len" => {
                if !arity(self, 1) {
                    return Type::Int;
                }
                let t = self.expr(&mut args[0], None);
                if !matches!(t, Type::Str | Type::Array(_) | Type::Dict(..) | Type::Error) {
                    self.err(args[0].span, format!("`len` works on a list or a `str`, not a `{}`", t));
                }
                Type::Int
            }
            "some" => {
                if !arity(self, 1) {
                    return Type::Error;
                }
                let want = match expected {
                    Some(Type::Maybe(t)) => Some((**t).clone()),
                    _ => None,
                };
                let t = self.expr(&mut args[0], want.as_ref());
                match t {
                    Type::Void => {
                        self.err(args[0].span, "this doesn't produce a value");
                        Type::Error
                    }
                    Type::Error => Type::Error,
                    Type::Maybe(_) => {
                        self.err(args[0].span, "this is already a `?` value");
                        Type::Error
                    }
                    t => Type::Maybe(Box::new(t)),
                }
            }
            "ok" => {
                let want = match expected {
                    Some(Type::Result(t)) => Some((**t).clone()),
                    _ => None,
                };
                if args.is_empty() {
                    return match want {
                        Some(Type::Void) => Type::Result(Box::new(Type::Void)),
                        _ => {
                            self.err(span, "`ok()` with nothing in it is only for `!void` results");
                            Type::Error
                        }
                    };
                }
                if !arity(self, 1) {
                    return Type::Error;
                }
                let t = self.expr(&mut args[0], want.as_ref());
                match t {
                    Type::Void => {
                        self.err(args[0].span, "this doesn't produce a value");
                        Type::Error
                    }
                    Type::Error => Type::Error,
                    t => Type::Result(Box::new(t)),
                }
            }
            "err" => {
                if !arity(self, 1) {
                    return Type::Error;
                }
                let t = self.expr(&mut args[0], Some(&Type::Str));
                if !same(&t, &Type::Str) {
                    self.err(args[0].span, format!("an error is described with a `str`, but this is `{}`", t));
                }
                match expected {
                    Some(r @ Type::Result(_)) => r.clone(),
                    _ => {
                        self.errors.push(
                            Diag::new(span, "can't tell what type this `err` is")
                                .hint("use it where a `!T` is expected, like `return err(\"...\")`"),
                        );
                        Type::Error
                    }
                }
            }
            "unwrap_or" => {
                if !arity(self, 2) {
                    return Type::Error;
                }
                let t = self.expr(&mut args[0], None);
                let inner = match &t {
                    Type::Result(i) if **i == Type::Void => {
                        self.err(args[0].span, "this result holds no value to unwrap");
                        Type::Error
                    }
                    Type::Maybe(i) | Type::Result(i) => (**i).clone(),
                    Type::Error => Type::Error,
                    other => {
                        self.err(args[0].span, format!("`unwrap_or` needs a `?` or `!` value, not a `{}`", other));
                        Type::Error
                    }
                };
                let d = self.expr(&mut args[1], Some(&inner));
                if !same(&inner, &d) {
                    self.err(args[1].span, format!("the default must be a `{}`, but this is `{}`", inner, d));
                }
                inner
            }
            "push" | "pop" => {
                let n = if name == "push" { 2 } else { 1 };
                if !arity(self, n) {
                    return Type::Error;
                }
                let t = self.expr(&mut args[0], None);
                let elem = match &t {
                    Type::Array(e) => (**e).clone(),
                    Type::Error => Type::Error,
                    other => {
                        self.err(args[0].span, format!("`{}` needs a list, not a `{}`", name, other));
                        Type::Error
                    }
                };
                let a0 = args[0].clone();
                self.need_mutable(&a0, a0.span, &format!("`{}` to", name));
                if name == "push" {
                    let vt = self.expr(&mut args[1], Some(&elem));
                    if !same(&elem, &vt) {
                        self.err(args[1].span, format!("this list holds `{}`, but this is `{}`", elem, vt));
                    }
                    Type::Void
                } else {
                    elem
                }
            }
            "@has" | "@remove" => {
                let shown = &name[1..];
                if args.len() != 2 {
                    self.err(span, format!("`{}` takes 1 value(s), but {} were given", shown, args.len() - 1));
                    return Type::Bool;
                }
                let Type::Dict(k, _) = self.expr(&mut args[0], None) else { return Type::Error };
                if name == "@remove" {
                    let on = args[0].clone();
                    self.need_mutable(&on, span, "call `remove` on");
                }
                let t = self.expr(&mut args[1], Some(&k));
                if !same(&k, &t) {
                    self.err(args[1].span, format!("the keys of this dictionary are `{}`, but this is `{}`", k, t));
                }
                Type::Bool
            }
            "@keys" | "@values" => {
                if args.len() != 1 {
                    self.err(span, format!("`{}` takes 0 value(s), but {} were given", &name[1..], args.len() - 1));
                }
                match self.expr(&mut args[0], None) {
                    Type::Dict(k, v) => Type::Array(if name == "@keys" { k } else { v }),
                    _ => Type::Error,
                }
            }
            _ => {
                let key = match self.resolve_fn(name, span) {
                    Ok(k) => k,
                    Err(()) => {
                        for a in args.iter_mut() {
                            self.expr(a, None);
                        }
                        return Type::Error;
                    }
                };
                if !self.fns.contains_key(&key) {
                    let d = Diag::new(span, format!("unknown function `{}`", name));
                    self.errors.push(match name {
                        _ if self.self_ty.as_ref().is_some_and(|t| self.method_key(t, name).is_some()) => {
                            d.hint(format!("write `self.{}(...)`", name))
                        }
                        "println" | "printf" | "echo" | "puts" => d.hint("use `print(...)`"),
                        "length" | "size" | "count" => d.hint("use `len(...)`"),
                        "append" | "add" => d.hint("use `push(list, value)`"),
                        "str" | "string" => d.hint("use `to_str(...)`"),
                        "int" => d.hint("use `to_int(...)` or `parse_int(text)`"),
                        "float" => d.hint("use `to_float(...)` or `parse_float(text)`"),
                        "substr" | "substring" => d.hint("use `slice(text, start, end)`"),
                        "index_of" | "indexOf" => d.hint("use `find(text, part)`"),
                        "input" => d.hint("use `read_line()`"),
                        "upper" => d.hint("use `to_upper(text)`"),
                        "lower" => d.hint("use `to_lower(text)`"),
                        _ => d,
                    });
                    for a in args.iter_mut() {
                        self.expr(a, None);
                    }
                    return Type::Error;
                }
                self.user_call(&key, name, args, span, expected, HashMap::new())
            }
        }
    }
}

/// Put the learned types into a default value, checked where it was
/// written.
fn fill_types(e: &mut Expr, b: &HashMap<String, Type>) {
    e.ty = subst(&e.ty, b);
    match &mut e.kind {
        ExprKind::Array(v) | ExprKind::Call(_, v) | ExprKind::Variant(_, _, Some(v)) => v.iter_mut().for_each(|x| fill_types(x, b)),
        ExprKind::Dict(v) => v.iter_mut().for_each(|(k, x)| {
            fill_types(k, b);
            fill_types(x, b);
        }),
        ExprKind::StructLit(_, f) => f.iter_mut().for_each(|(_, x, _)| fill_types(x, b)),
        _ => {}
    }
}

fn stmt_span(s: &Stmt) -> Span {
    match s {
        Stmt::Let { span, .. }
        | Stmt::Assign { span, .. }
        | Stmt::ForRange { span, .. }
        | Stmt::ForEach { span, .. }
        | Stmt::Match { span, .. }
        | Stmt::Return { span, .. } => *span,
        Stmt::Break(s) | Stmt::Continue(s) => *s,
        Stmt::Expr(e) => e.span,
        Stmt::If { cond, .. } | Stmt::While { cond, .. } => cond.span,
    }
}
