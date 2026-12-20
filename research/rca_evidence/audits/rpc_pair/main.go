// Offline syntactic witnesses only. Never build, import or run the input source.
package main

import (
 "encoding/json"
 "go/ast"
 "go/parser"
 "go/token"
 "os"
 "regexp"
 "strings"
)

type Input struct { Caller, Server string; Terms []string }
type Key struct { Method, Request, Field string }
type Evidence struct { Side string; Line, Use int }
type Result struct { Status string; Witnesses []Evidence }

func ident(x ast.Expr) string {
 if id,ok:=x.(*ast.Ident);ok{return id.Name}
 return ""
}

func typeName(x ast.Expr) string {
 if s,ok:=x.(*ast.SelectorExpr);ok{return s.Sel.Name}
 return ident(x)
}

func params(fn *ast.FuncDecl) map[string]string {
 result:=map[string]string{}
 for _,p:=range fn.Type.Params.List {
  typ:=p.Type
  if ptr,ok:=typ.(*ast.StarExpr);ok{typ=ptr.X}
  for _,n:=range p.Names {result[n.Name]=typeName(typ)}
 }
 return result
}

// Only straight-line reassignments to a single variable, never a declaration.
func reset(s ast.Stmt) string {
 a,ok:=s.(*ast.AssignStmt)
 if !ok || a.Tok!=token.ASSIGN || len(a.Lhs)!=1 || len(a.Rhs)!=1{return ""}
 lit,ok:=a.Rhs[0].(*ast.BasicLit)
 if !ok || lit.Kind!=token.STRING || lit.Value!="\"\""{return ""}
 return ident(a.Lhs[0])
}

func directCall(s ast.Stmt) *ast.CallExpr {
 var x ast.Expr
 switch v:=s.(type){
 case *ast.AssignStmt: if len(v.Rhs)==1{x=v.Rhs[0]}
 case *ast.ReturnStmt: if len(v.Results)==1{x=v.Results[0]}
 case *ast.ExprStmt: x=v.X
 }
 c,_:=x.(*ast.CallExpr)
 return c
}

var parts=regexp.MustCompile("[A-Z]?[a-z]+|[A-Z]+")
func relevant(method string,terms []string) bool {
 for _,word:=range parts.FindAllString(method,-1){
  for _,term:=range terms{if strings.ToLower(word)==term{return true}}
 }
 return false
}

func inspect(in Input) Result {
 fs:=token.NewFileSet()
 client,e:=parser.ParseFile(fs,"caller.go",in.Caller,0)
 server,f:=parser.ParseFile(fs,"server.go",in.Server,0)
 if e!=nil || f!=nil{return Result{Status:"parse_failed"}}
 line:=func(n ast.Node)int{return fs.PositionFor(n.Pos(),false).Line}
 sent:=map[Key][]Evidence{}
 for _,d:=range client.Decls{
  fn,ok:=d.(*ast.FuncDecl)
  if !ok || fn.Body==nil{continue}
  args:=params(fn)
  stmts:=fn.Body.List
  for i,s:=range stmts{
   call:=directCall(s)
   if call==nil{continue}
   method,ok:=call.Fun.(*ast.SelectorExpr)
   if !ok || !relevant(method.Sel.Name,in.Terms){continue}
   for _,arg:=range call.Args{
    addr,ok:=arg.(*ast.UnaryExpr)
    if !ok || addr.Op!=token.AND{continue}
    packet,ok:=addr.X.(*ast.CompositeLit)
    if !ok || typeName(packet.Type)==""{continue}
    for _,field:=range packet.Elts{
     kv,ok:=field.(*ast.KeyValueExpr)
     if !ok || ident(kv.Key)=="" || args[ident(kv.Value)]!="string"{continue}
     key:=Key{method.Sel.Name,typeName(packet.Type),ident(kv.Key)}
     ev:=Evidence{Side:"caller",Use:line(kv)}
     if i>0 && reset(stmts[i-1])==ident(kv.Value){ev.Line=line(stmts[i-1])}
     sent[key]=append(sent[key],ev)
    }
   }
  }
 }
 var findings []Evidence
 links:=0
 for _,d:=range server.Decls{
  fn,ok:=d.(*ast.FuncDecl)
  if !ok || fn.Recv==nil || fn.Body==nil{continue}
  args:=params(fn)
  stmts:=fn.Body.List
  for key,src:=range sent {
   if key.Method!=fn.Name.Name{continue}
   field:=func(x ast.Expr)bool{
    v,ok:=x.(*ast.SelectorExpr)
    return ok && v.Sel.Name==key.Field && args[ident(v.X)]==key.Request
   }
   var aliases=map[*ast.Object]int{}
   for i,s:=range stmts{
    a,ok:=s.(*ast.AssignStmt)
    if !ok || a.Tok!=token.DEFINE || len(a.Lhs)!=1 || len(a.Rhs)!=1 || !field(a.Rhs[0]){continue}
    id,ok:=a.Lhs[0].(*ast.Ident)
    if !ok || id.Obj==nil{continue}
    aliases[id.Obj]=0
    if i+1<len(stmts) && reset(stmts[i+1])==id.Name{aliases[id.Obj]=line(stmts[i+1])}
   }
   // A later write invalidates the alias witness regardless of control flow.
   ast.Inspect(fn.Body,func(n ast.Node)bool{
    if a,ok:=n.(*ast.AssignStmt);ok && a.Tok!=token.DEFINE{
     for _,x:=range a.Lhs{
      if id,ok:=x.(*ast.Ident);ok && aliases[id.Obj]!=line(a){delete(aliases,id.Obj)}
     }
    }
    return true
   })
   ast.Inspect(fn.Body,func(n ast.Node)bool{
    b,ok:=n.(*ast.BinaryExpr)
    if !ok || (b.Op!=token.EQL && b.Op!=token.NEQ){return true}
    for _,x:=range []ast.Expr{b.X,b.Y}{
     at,found:=0,field(x)
     if id,ok:=x.(*ast.Ident);ok{at,found=aliases[id.Obj]}
     if !found{continue}
     links+=len(src)
     for _,ev:=range src{if ev.Line>0{findings=append(findings,ev)}}
     if at>0 && at<line(b){findings=append(findings,Evidence{"server",at,line(b)})}
    }
    return true
   })
  }
 }
 if links!=1{return Result{Status:"no_unique_link"}}
 if len(findings)!=1{return Result{Status:"no_unique_reset",Witnesses:findings}}
 return Result{Status:findings[0].Side,Witnesses:findings}
}

func main(){
 var in Input
 if json.NewDecoder(os.Stdin).Decode(&in)!=nil{os.Exit(1)}
 json.NewEncoder(os.Stdout).Encode(inspect(in))
}
