//! Generic functions and types become ordinary ones (0.13).
//!
//! The checker checks a generic function once, with its type names
//! standing for "any type that can do this". Here, every different set of
//! types it's used with gets its own copy, with the real types filled in,
//! so the code generator never sees a type name and generic code runs as
//! fast as code written for one type. Copies are made in the order they're
//! first used, so the output is the same every time.

use crate::ast::*;
use crate::checker::{canonical, subst, Checked, FnSig};
use crate::codegen::mangle;
use crate::diag::Diag;
use std::collections::{HashMap, HashSet, VecDeque};

/// `struct Box<T> { inner: [Box<[T]>] }` needs a new type for every type
/// it makes, forever. Real programs stay far below this.
const MAX_TYPE_DEPTH: u32 = 32;
const MAX_COPIES: usize = 20_000;

struct Mono {
    generic: Checked,
    out: Checked,
    made: HashSet<String>,
    /// functions to write out: key of the generic one, its types, new key
    queue: VecDeque<(String, Vec<Type>, String)>,
    error: Option<String>,
}

fn depth(t: &Type) -> u32 {
    match t {
        Type::Array(i) | Type::Maybe(i) | Type::Result(i) => 1 + depth(i),
        Type::Dict(k, v) => 1 + depth(k).max(depth(v)),
        Type::Struct(_, a) | Type::Enum(_, a) => 1 + a.iter().map(depth).max().unwrap_or(0),
        _ => 1,
    }
}

pub fn expand(mods: &mut [Module], checked: Checked) -> Result<Checked, Diag> {
    let mut m = Mono {
        out: Checked {
            struct_fields: HashMap::new(),
            enum_variants: HashMap::new(),
            type_params: HashMap::new(),
            fn_params: HashMap::new(),
            named_types: Vec::new(),
            fns: HashMap::new(),
        },
        generic: checked,
        made: HashSet::new(),
        queue: VecDeque::new(),
        error: None,
    };
    for t in m.generic.named_types.clone() {
        if let Type::Struct(n, _) | Type::Enum(n, _) = &t {
            if m.generic.type_params[n].is_empty() {
                m.ty(&t);
            }
        }
    }
    // where each generic function is written
    let mut bodies: HashMap<String, (usize, FnDecl)> = HashMap::new();
    let none = HashMap::new();
    for (mi, module) in mods.iter_mut().enumerate() {
        let mname = module.name.clone();
        let mut keep = Vec::new();
        for mut f in std::mem::take(&mut module.prog.fns) {
            let key = canonical(&mname, &f.local_name());
            if m.generic.fn_params[&key].is_empty() {
                m.function(&mut f, &key, &key, &none);
                keep.push(f);
            } else {
                bodies.insert(key, (mi, f));
            }
        }
        module.prog.fns = keep;
    }
    while let (Some((from, types, key)), None) = (m.queue.pop_front(), &m.error) {
        let (mi, f) = &bodies[&from];
        let mut f = f.clone();
        let b = m.generic.fn_params[&from].iter().cloned().zip(types).collect();
        m.function(&mut f, &from, &key, &b);
        if let Some(e) = m.error.take() {
            let mut d = Diag::new(f.span, e);
            d.file = Some(*mi);
            return Err(d);
        }
        // the key without its module, which `canonical` adds again
        f.name = match mods[*mi].name.as_str() {
            "" => key,
            n => key[n.len() + 1..].to_string(),
        };
        f.owner = None;
        mods[*mi].prog.fns.push(f);
    }
    match m.error {
        Some(e) => {
            let mut d = Diag::new(crate::diag::Span::new(1, 1), e);
            d.file = Some(0);
            Err(d)
        }
        None => Ok(m.out),
    }
}

impl Mono {
    fn too_many(&mut self, what: &str) {
        if self.error.is_none() {
            self.error = Some(format!("`{}` needs more and more types, so it would never end", what));
        }
    }

    /// The type without any type names left. A generic struct or enum
    /// gets a new name that no program can write: it starts with a digit.
    fn ty(&mut self, t: &Type) -> Type {
        let b = |t: Type| Box::new(t);
        match t {
            Type::Array(i) => Type::Array(b(self.ty(i))),
            Type::Maybe(i) => Type::Maybe(b(self.ty(i))),
            Type::Result(i) => Type::Result(b(self.ty(i))),
            Type::Dict(k, v) => Type::Dict(b(self.ty(k)), b(self.ty(v))),
            Type::Struct(n, a) | Type::Enum(n, a) => {
                if depth(t) > MAX_TYPE_DEPTH || self.made.len() > MAX_COPIES {
                    self.too_many(n);
                }
                if self.error.is_some() {
                    return Type::Int;
                }
                let args: Vec<Type> = a.iter().map(|x| self.ty(x)).collect();
                let name = if args.is_empty() {
                    n.clone()
                } else {
                    let m: String = args.iter().map(mangle).collect();
                    format!("{}_{}{}_{}", args.len(), n.len(), n, m)
                };
                let is_enum = matches!(t, Type::Enum(..));
                let new = if is_enum { Type::Enum(name.clone(), vec![]) } else { Type::Struct(name.clone(), vec![]) };
                if self.made.insert(name.clone()) {
                    // named before its parts: they may mention it again
                    self.out.named_types.push(new.clone());
                    let b = self.generic.type_params[n].iter().cloned().zip(a.iter().cloned()).collect();
                    if is_enum {
                        let vs = self.generic.enum_variants[n].clone();
                        let vs = vs.into_iter().map(|(v, p)| (v, p.iter().map(|t| self.ty(&subst(t, &b))).collect())).collect();
                        self.out.enum_variants.insert(name, vs);
                    } else {
                        let fs = self.generic.struct_fields[n].clone();
                        let fs = fs.into_iter().map(|(f, t)| (f, self.ty(&subst(&t, &b)))).collect();
                        self.out.struct_fields.insert(name, fs);
                    }
                }
                new
            }
            _ => t.clone(),
        }
    }

    fn function(&mut self, f: &mut FnDecl, from: &str, key: &str, b: &HashMap<String, Type>) {
        let sig = self.generic.fns[from].clone();
        let sig = FnSig {
            params: sig.params.iter().map(|t| self.ty(&subst(t, b))).collect(),
            ret: self.ty(&subst(&sig.ret, b)),
            changes_self: sig.changes_self,
        };
        self.out.fns.insert(key.to_string(), sig);
        self.block(&mut f.body, b);
    }

    fn block(&mut self, body: &mut Block, b: &HashMap<String, Type>) {
        for s in body {
            match s {
                Stmt::Let { value, .. } | Stmt::Expr(value) => self.expr(value, b),
                Stmt::Assign { target, value, .. } => {
                    self.expr(target, b);
                    self.expr(value, b);
                }
                Stmt::If { cond, then, els } => {
                    self.expr(cond, b);
                    self.block(then, b);
                    if let Some(e) = els {
                        self.block(e, b);
                    }
                }
                Stmt::While { cond, body } => {
                    self.expr(cond, b);
                    self.block(body, b);
                }
                Stmt::ForRange { start, end, body, .. } => {
                    self.expr(start, b);
                    self.expr(end, b);
                    self.block(body, b);
                }
                Stmt::ForEach { iter, body, .. } => {
                    self.expr(iter, b);
                    self.block(body, b);
                }
                Stmt::Return { value, .. } => {
                    if let Some(v) = value {
                        self.expr(v, b);
                    }
                }
                Stmt::Match { value, arms, .. } => {
                    self.expr(value, b);
                    for a in arms {
                        self.block(&mut a.body, b);
                    }
                }
                Stmt::Break(_) | Stmt::Continue(_) => {}
            }
        }
    }

    fn expr(&mut self, e: &mut Expr, b: &HashMap<String, Type>) {
        e.ty = self.ty(&subst(&e.ty, b));
        match &mut e.kind {
            ExprKind::Int(_) | ExprKind::Float(_) | ExprKind::Bool(_) | ExprKind::Var(_) | ExprKind::NoneLit => {}
            ExprKind::Str(pieces) => {
                for p in pieces {
                    if let StrPiece::Expr(x) = p {
                        self.expr(x, b);
                    }
                }
            }
            ExprKind::Unary(_, x) | ExprKind::Field(x, _) | ExprKind::Try(x) | ExprKind::Named(_, x) => self.expr(x, b),
            ExprKind::Binary(_, x, y) | ExprKind::Index(x, y) => {
                self.expr(x, b);
                self.expr(y, b);
            }
            ExprKind::Array(v) => v.iter_mut().for_each(|x| self.expr(x, b)),
            ExprKind::Dict(v) => v.iter_mut().for_each(|(k, x)| {
                self.expr(k, b);
                self.expr(x, b);
            }),
            ExprKind::StructLit(name, fields) => {
                fields.iter_mut().for_each(|(_, x, _)| self.expr(x, b));
                if let Type::Struct(n, _) = &e.ty {
                    *name = n.clone();
                }
            }
            ExprKind::Variant(name, _, args) => {
                args.iter_mut().flatten().for_each(|x| self.expr(x, b));
                if let Type::Enum(n, _) = &e.ty {
                    *name = n.clone();
                }
            }
            ExprKind::Call(name, args) => {
                args.iter_mut().for_each(|x| self.expr(x, b));
                if !e.targs.is_empty() {
                    let types: Vec<Type> = e.targs.iter().map(|t| self.ty(&subst(t, b))).collect();
                    if types.iter().any(|t| depth(t) > MAX_TYPE_DEPTH) || self.made.len() > MAX_COPIES {
                        self.too_many(name);
                    }
                    if self.error.is_some() {
                        return;
                    }
                    let m: String = types.iter().map(mangle).collect();
                    let key = format!("{}<{}>", name, m);
                    if self.made.insert(key.clone()) {
                        // the original types: fields are looked up by them
                        let types = e.targs.iter().map(|t| subst(t, b)).collect();
                        self.queue.push_back((name.clone(), types, key.clone()));
                    }
                    *name = key;
                    e.targs = Vec::new();
                }
            }
            ExprKind::Method(..) | ExprKind::TypeCall(..) => unreachable!("the checker made these calls"),
        }
    }
}
