// Static one-file expansion. Never compile, import, or execute observed code.
package main

import (
 "encoding/json"
 "go/ast"
 "go/parser"
 "go/token"
 "go/types"
 "os"
 "regexp"
 "sort"
 "strings"
)

type Input struct { Source, Extra string; Terms []string }
type Report struct {
 Status string
 Missing []string
 Linked []string
 AppendLines []int
}
type Function struct { Decl *ast.FuncDecl; Receiver, Type string; Extra bool }
var words=regexp.MustCompile("[A-Z]?[a-z]+|[A-Z]+")
func id(e ast.Expr) string {
 if n,ok:=e.(*ast.Ident);ok{return n.Name}
 return ""
}
func analyze(in Input) Report {
 fs:=token.NewFileSet()
 defs:=map[string]Function{}
 queue:=[]string{}
 pkg:=""
 for i,src:=range []string{in.Source,in.Extra} {
  if i==1 && src==""{continue}
  f,err:=parser.ParseFile(fs,"input.go",src,0)
  if err!=nil || (i==1 && f.Name.Name!=pkg){return Report{Status:"invalid_pair"}}
  pkg=f.Name.Name
  for _,decl:=range f.Decls{
   d,ok:=decl.(*ast.FuncDecl)
   if !ok || d.Body==nil || d.Name.Name=="init"{continue}
   fn:=Function{Decl:d,Extra:i==1}
   if d.Recv!=nil{
    r:=d.Recv.List[0]
    t:=r.Type
    if ptr,ok:=t.(*ast.StarExpr);ok{t=ptr.X}
    fn.Type=id(t)
    if fn.Type==""{continue}
    if len(r.Names)==1{fn.Receiver=r.Names[0].Name}
   }
   key:=fn.Type+"."+d.Name.Name
   if _,exists:=defs[key];exists{return Report{Status:"ambiguous_declaration"}}
   defs[key]=fn
   if i==0 && d.Name.IsExported(){
    for _,w:=range words.FindAllString(d.Name.Name,-1){
     for _,term:=range in.Terms{
      if strings.ToLower(w)==term {queue=append(queue,key)}
     }
    }
   }
  }
 }
 if len(queue)==0{return Report{Status:"no_operation"}}
 result:=Report{Status:"static_only"}
 seen:=map[string]bool{}
 missing:=map[string]bool{}
 linked:=map[string]bool{}
 for len(queue)>0{
  key:=queue[0]; queue=queue[1:]
  if seen[key]{continue}
  seen[key]=true
  fn:=defs[key]
  ast.Inspect(fn.Decl.Body,func(n ast.Node)bool{
   if _,closure:=n.(*ast.FuncLit);closure{return false}
   if fn.Extra {
    if loop,ok:=n.(*ast.ForStmt);ok {
     for _,stmt:=range loop.Body.List{
      a,ok:=stmt.(*ast.AssignStmt)
      if !ok || a.Tok!=token.ASSIGN || len(a.Lhs)!=1 || len(a.Rhs)!=1{continue}
      call,ok:=a.Rhs[0].(*ast.CallExpr)
      if !ok || id(call.Fun)!="append" || len(call.Args)<2 || id(a.Lhs[0])=="" || id(a.Lhs[0])!=id(call.Args[0]){continue}
      result.AppendLines=append(result.AppendLines,fs.PositionFor(a.Pos(),false).Line)
     }
    }
   }
   c,ok:=n.(*ast.CallExpr)
   if !ok{return true}
   var next string
   switch name:=c.Fun.(type){
   case *ast.Ident:
    if name.Obj!=nil && name.Obj.Kind!=ast.Fun{return true}
    next="."+name.Name
    if _,found:=defs[next];!found && !fn.Extra && types.Universe.Lookup(name.Name)==nil{
     missing[name.Name]=true
    }
   case *ast.SelectorExpr:
    if fn.Receiver=="" || id(name.X)!=fn.Receiver{return true}
    next=fn.Type+"."+name.Sel.Name
   }
   if dst,ok:=defs[next];ok{
    if dst.Extra && !fn.Extra{linked[dst.Decl.Name.Name]=true}
    queue=append(queue,next)
   }
   return true
  })
 }
 for x:=range missing{result.Missing=append(result.Missing,x)}
 for x:=range linked{result.Linked=append(result.Linked,x)}
 sort.Strings(result.Missing);sort.Strings(result.Linked);sort.Ints(result.AppendLines)
 return result
}
func main(){
 var in Input
 if json.NewDecoder(os.Stdin).Decode(&in)!=nil{os.Exit(1)}
 json.NewEncoder(os.Stdout).Encode(analyze(in))
}
