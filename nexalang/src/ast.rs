//! Syntax tree. The checker fills in `Expr::ty`.

use crate::diag::Span;
use std::fmt;

#[derive(Debug, Clone, PartialEq)]
pub enum Type {
    Int,
    Float,
    Bool,
    Str,
    Void,
    Array(Box<Type>),
    /// A struct and the types it was made with (`Stack<int>`), if any.
    Struct(String, Vec<Type>),
    Enum(String, Vec<Type>),
    /// `{K: V}`: a dictionary (0.13).
    Dict(Box<Type>, Box<Type>),
    /// A type name of a generic function, struct or enum (0.13): `T`.
    /// None are left after `mono`.
    Param(String),
    /// `?T`: a value or nothing.
    Maybe(Box<Type>),
    /// `!T`: a value, or an error message.
    Result(Box<Type>),
    /// Not checked yet.
    Unknown,
    /// Already reported; matches anything so one mistake gives one error.
    Error,
}

impl fmt::Display for Type {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        match self {
            Type::Int => write!(f, "int"),
            Type::Float => write!(f, "float"),
            Type::Bool => write!(f, "bool"),
            Type::Str => write!(f, "str"),
            Type::Void => write!(f, "nothing"),
            Type::Array(t) => write!(f, "[{}]", t),
            Type::Struct(n, a) | Type::Enum(n, a) => {
                write!(f, "{}", n)?;
                if !a.is_empty() {
                    write!(f, "<{}>", a.iter().map(|t| t.to_string()).collect::<Vec<_>>().join(", "))?;
                }
                Ok(())
            }
            Type::Dict(k, v) => write!(f, "{{{}: {}}}", k, v),
            Type::Param(n) => write!(f, "{}", n),
            Type::Maybe(t) => write!(f, "?{}", t),
            Type::Result(t) => write!(f, "!{}", t),
            Type::Unknown | Type::Error => write!(f, "?"),
        }
    }
}

#[derive(Debug, Clone)]
pub enum TypeExpr {
    Named(String, Span),
    /// `Stack<int>` (0.13)
    Generic(String, Vec<TypeExpr>, Span),
    /// `{str: int}` (0.13)
    Dict(Box<TypeExpr>, Box<TypeExpr>, Span),
    Array(Box<TypeExpr>, Span),
    Maybe(Box<TypeExpr>, Span),
    Result(Box<TypeExpr>, Span),
}

impl TypeExpr {
    pub fn span(&self) -> Span {
        match self {
            TypeExpr::Generic(_, _, s) | TypeExpr::Dict(_, _, s) => *s,
            TypeExpr::Named(_, s) | TypeExpr::Array(_, s) | TypeExpr::Maybe(_, s) | TypeExpr::Result(_, s) => *s,
        }
    }
}

/// One source file: the main program (index 0), a file it uses, or a
/// standard module.
#[derive(Debug, Clone)]
pub struct Module {
    /// "" for the main program
    pub name: String,
    /// shown in error messages
    pub file: String,
    pub src: String,
    pub is_std: bool,
    pub prog: Program,
}

#[derive(Debug, Clone)]
pub struct Program {
    /// `use name` lines: module name and where.
    pub uses: Vec<(String, Span)>,
    pub structs: Vec<StructDecl>,
    pub enums: Vec<EnumDecl>,
    pub fns: Vec<FnDecl>,
}

#[derive(Debug, Clone)]
pub struct Variant {
    pub name: String,
    pub payload: Vec<TypeExpr>,
    pub span: Span,
}

/// What a generic type must be able to do: `T: Ordered` (0.13).
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Limit {
    /// `==` and `!=`
    Equal,
    /// also `<`, `<=`, `>` and `>=`
    Ordered,
    /// can go into text
    Text,
    /// can be the key of a dictionary (and compared with `==`)
    Key,
}

impl Limit {
    pub const ALL: [Limit; 4] = [Limit::Equal, Limit::Ordered, Limit::Text, Limit::Key];
    pub fn name(self) -> &'static str {
        match self {
            Limit::Equal => "Equal",
            Limit::Ordered => "Ordered",
            Limit::Text => "Text",
            Limit::Key => "Key",
        }
    }
}

/// One name in `<T: Ordered, U>`.
#[derive(Debug, Clone)]
pub struct TypeParam {
    pub name: String,
    pub limits: Vec<Limit>,
    pub span: Span,
}

#[derive(Debug, Clone)]
pub struct EnumDecl {
    pub public: bool,
    pub name: String,
    pub tparams: Vec<TypeParam>,
    pub variants: Vec<Variant>,
    pub span: Span,
}

/// One `pattern => { ... }` in a `match`.
#[derive(Debug, Clone)]
pub struct Arm {
    pub pattern: Pattern,
    pub body: Block,
    pub span: Span,
}

#[derive(Debug, Clone)]
pub enum Pattern {
    /// `_`
    Wildcard,
    /// `none`
    NoneLit,
    /// `3`, `-1`
    Int(i64),
    /// `"yes"`
    Str(String),
    /// `Name`, `Name(a, b)`, `Enum.Name(a)`, `some(x)`. `binds` is None
    /// when written without parentheses.
    Case { qual: Option<String>, name: String, binds: Option<Vec<(String, Span)>> },
}

#[derive(Debug, Clone)]
pub struct Field {
    pub name: String,
    pub ty: TypeExpr,
    /// `= value`: used when none is given (0.13).
    pub default: Option<Expr>,
    pub span: Span,
}

#[derive(Debug, Clone)]
pub struct StructDecl {
    pub public: bool,
    pub name: String,
    pub tparams: Vec<TypeParam>,
    pub fields: Vec<Field>,
    pub span: Span,
}

#[derive(Debug, Clone)]
pub struct FnDecl {
    pub public: bool,
    pub name: String,
    /// The struct or enum it was written in (0.13).
    pub owner: Option<String>,
    /// Takes `self` (first in `params`).
    pub has_self: bool,
    /// Takes `var self`: it may change the value it's called on.
    pub changes_self: bool,
    /// Its own type names; a method also has its owner's.
    pub tparams: Vec<TypeParam>,
    pub params: Vec<Field>,
    pub ret: Option<TypeExpr>,
    pub body: Block,
    pub span: Span,
    /// Line of the closing `}` (for the "ended without returning" trap).
    pub end: Span,
}

impl FnDecl {
    /// The name inside its module: `f`, or `Type::f` for a method.
    pub fn local_name(&self) -> String {
        match &self.owner {
            Some(o) => format!("{}::{}", o, self.name),
            None => self.name.clone(),
        }
    }
}

pub type Block = Vec<Stmt>;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum AssignOp {
    Set,
    Add,
    Sub,
    Mul,
    Div,
    Rem,
}

#[derive(Debug, Clone)]
pub enum Stmt {
    Let { name: String, mutable: bool, ty: Option<TypeExpr>, value: Expr, span: Span },
    Assign { target: Expr, op: AssignOp, value: Expr, span: Span },
    Expr(Expr),
    If { cond: Expr, then: Block, els: Option<Block> },
    While { cond: Expr, body: Block },
    ForRange { var: String, start: Expr, end: Expr, body: Block, span: Span },
    /// `for x in list`, `for i, x in list` and `for key, value in dict`
    /// (`second` holds the second name).
    ForEach { var: String, second: Option<(String, Span)>, iter: Expr, body: Block, span: Span },
    Return { value: Option<Expr>, span: Span },
    Match { value: Expr, arms: Vec<Arm>, span: Span },
    Break(Span),
    Continue(Span),
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum BinOp {
    Add,
    Sub,
    Mul,
    Div,
    Rem,
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
    And,
    Or,
}

impl BinOp {
    pub fn symbol(self) -> &'static str {
        match self {
            BinOp::Add => "+",
            BinOp::Sub => "-",
            BinOp::Mul => "*",
            BinOp::Div => "/",
            BinOp::Rem => "%",
            BinOp::Eq => "==",
            BinOp::Ne => "!=",
            BinOp::Lt => "<",
            BinOp::Le => "<=",
            BinOp::Gt => ">",
            BinOp::Ge => ">=",
            BinOp::And => "and",
            BinOp::Or => "or",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum UnOp {
    Neg,
    Not,
}

#[derive(Debug, Clone)]
pub enum StrPiece {
    Lit(String),
    Expr(Expr),
}

#[derive(Debug, Clone)]
pub enum ExprKind {
    Int(i64),
    Float(f64),
    Bool(bool),
    Str(Vec<StrPiece>),
    Var(String),
    Unary(UnOp, Box<Expr>),
    Binary(BinOp, Box<Expr>, Box<Expr>),
    Call(String, Vec<Expr>),
    Field(Box<Expr>, String),
    Index(Box<Expr>, Box<Expr>),
    Array(Vec<Expr>),
    StructLit(String, Vec<(String, Expr, Span)>),
    /// `Enum.Variant` or `Enum.Variant(args)`; args None without parens.
    Variant(String, String, Option<Vec<Expr>>),
    /// `none`
    NoneLit,
    /// `{key: value, ...}` (0.13)
    Dict(Vec<(Expr, Expr)>),
    /// `value.name(args)` (0.13). The checker turns it into a `Call`.
    Method(Box<Expr>, String, Vec<Expr>),
    /// `Type.name(args)`, a function of a type (0.13); also becomes a `Call`.
    TypeCall(String, String, Vec<Expr>),
    /// `name: value` in a call (0.13); only as an argument, and gone after
    /// the checker.
    Named(String, Box<Expr>),
    /// `value?`: the value inside a `?T` / `!T`, or leave the function
    /// with `none` / the error.
    Try(Box<Expr>),
}

#[derive(Debug, Clone)]
pub struct Expr {
    pub kind: ExprKind,
    pub span: Span,
    pub ty: Type,
    /// Types written after the name: `Stack<int> { ... }` (0.13).
    pub given: Vec<TypeExpr>,
    /// For a call to a generic function: what its type names stand for.
    pub targs: Vec<Type>,
}

impl Expr {
    pub fn new(kind: ExprKind, span: Span) -> Self {
        Expr { kind, span, ty: Type::Unknown, given: Vec::new(), targs: Vec::new() }
    }
}
