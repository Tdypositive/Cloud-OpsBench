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
 "strconv"
 "strings"
)

type Input struct { Source, Extra string; Terms []string }
type Report struct {
 Status string
 Missing []string
 Linked []string
 AppendLines []int
 SleepLines []int
}
type Function struct { Decl *ast.FuncDecl; Receiver, Type string; Extra bool }
var words=regexp.MustCompile("[A-Z]?[a-z]+|[A-Z]+")
func id(e ast.Expr) string {
 if n,ok:=e.(*ast.Ident);ok{return n.Name}
 return ""
}
func analyze(in Input) Report { return trace(in,false) }
func trace(in Input, httpRoots bool) Report {
 fs:=token.NewFileSet()
 defs:=map[string]Function{}
 queue:=[]string{}
 clock:=""
 web:=""
 pkg:=""
 for i,src:=range []string{in.Source,in.Extra} {
  if i==1 && src==""{continue}
  f,err:=parser.ParseFile(fs,"input.go",src,0)
  if err!=nil || (i==1 && f.Name.Name!=pkg){return Report{Status:"invalid_pair"}}
  pkg=f.Name.Name
  if i==0 {
   for _,imp:=range f.Imports {
    if imp.Path.Value==`"net/http"` {
     web="http"
     if imp.Name!=nil {web=imp.Name.Name}
    }
    if imp.Path.Value==`"time"` {
     clock="time"
     if imp.Name!=nil {clock=imp.Name.Name}
    }
   }
  }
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
   if i==0 && httpRoots && handler(d,web){queue=append(queue,key)}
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
   if !fn.Extra && fixedSleep(c,clock){
    result.SleepLines=append(result.SleepLines,fs.PositionFor(c.Pos(),false).Line)
   }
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
 json.NewEncoder(os.Stdout).Encode(trace(in,len(os.Args)==2 && os.Args[1]=="--http-roots"))
}

// Only a literal duration on a statically linked path in the primary file.
func fixedSleep(c *ast.CallExpr, clock string) bool {
 selector:=func(e ast.Expr)string{
  s,ok:=e.(*ast.SelectorExpr)
  if !ok{return ""}
  x,ok:=s.X.(*ast.Ident)
  if !ok || clock=="" || x.Name!=clock || x.Obj!=nil{return ""}
  return s.Sel.Name
 }
 if selector(c.Fun)!="Sleep" || len(c.Args)!=1{return false}
 mul,ok:=c.Args[0].(*ast.BinaryExpr)
 if !ok || mul.Op!=token.MUL{return false}
 for _,pair:=range [][2]ast.Expr{{mul.X,mul.Y},{mul.Y,mul.X}}{
  switch selector(pair[0]){
  case "Nanosecond","Microsecond","Millisecond","Second","Minute","Hour":
  default:continue
  }
  value:=pair[1]
  if cast,ok:=value.(*ast.CallExpr);ok && selector(cast.Fun)=="Duration" && len(cast.Args)==1{
   value=cast.Args[0]
  }
  if n,ok:=value.(*ast.BasicLit);ok && n.Kind==token.INT{
   num,err:=strconv.ParseInt(n.Value,0,64)
   return err==nil && num>0
  }
 }
 return false
}

// An HTTP handler need not be exported. Signature alone does not prove registration.
func handler(d *ast.FuncDecl, web string) bool {
 if web=="" || d.Type.Results!=nil || d.Type.Params.NumFields()!=2 || len(d.Type.Params.List)!=2{return false}
 match:=func(e ast.Expr,name string)bool{
  s,ok:=e.(*ast.SelectorExpr)
  return ok && id(s.X)==web && s.Sel.Name==name
 }
 ptr,ok:=d.Type.Params.List[1].Type.(*ast.StarExpr)
 return ok && match(d.Type.Params.List[0].Type,"ResponseWriter") && match(ptr.X,"Request")
}
