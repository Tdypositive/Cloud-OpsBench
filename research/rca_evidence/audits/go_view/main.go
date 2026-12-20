// Offline only. Parse source as data, without loading imports or executing it.
package main

import (
 "encoding/json"
 "go/ast"
 "go/parser"
 "go/scanner"
 "go/token"
 "io"
 "os"
 "reflect"
 "strings"
)

type View struct {
 Text string
 Hidden [][2]int
 Loops int
 Valid bool
}

type Lexeme struct { Line int; Token token.Token; Literal string }

func tokens(s string) []Lexeme {
 fs:=token.NewFileSet()
 var scan scanner.Scanner
 scan.Init(fs.AddFile("",-1,len(s)),[]byte(s),func(token.Position,string){},0)
 var out []Lexeme
 for {
  p,t,l:=scan.Scan()
  if t==token.EOF {break}
  out=append(out,Lexeme{fs.PositionFor(p,false).Line,t,l})
 }
 return out
}

func project(raw string, excerpt bool) View {
 fallback:=View{Text:raw}
 fs:=token.NewFileSet()
 f,err:=parser.ParseFile(fs,"input.go",raw,parser.ParseComments|parser.SkipObjectResolution)
 if err!=nil {return fallback}
 line:=func(p token.Pos) int {return fs.PositionFor(p,false).Line}
 lines:=strings.Split(raw,"\n")
 protected:=map[int]bool{}
 v:=View{Valid:true}
 ast.Inspect(f,func(n ast.Node)bool{
  switch x:=n.(type) {
  case *ast.BasicLit:
   if line(x.Pos())!=line(x.End()) {
    for i:=line(x.Pos());i<=line(x.End());i++ {protected[i]=true}
   }
  case *ast.ForStmt,*ast.RangeStmt: v.Loops++
  }
  return true
 })
 for _,g:=range f.Comments {
  for _,c:=range g.List {
   start:=line(c.Pos())
   if strings.HasPrefix(c.Text,"// ") && strings.TrimSpace(lines[start-1])==strings.TrimSpace(c.Text) &&
     !strings.HasPrefix(c.Text,"// +build") && !strings.HasPrefix(c.Text,"// #") {
    lines[start-1]=""
   }
  }
 }
 if excerpt {
  for _,d:=range f.Decls {
   fn,ok:=d.(*ast.FuncDecl)
   if !ok || fn.Body==nil {continue}
   loop:=false
   ast.Inspect(fn.Body,func(n ast.Node)bool {
    switch n.(type) {case *ast.ForStmt,*ast.RangeStmt: loop=true}
    return !loop
   })
   a,b:=line(fn.Body.Lbrace),line(fn.Body.Rbrace)
   if loop || b-a<3 || !strings.HasSuffix(strings.TrimSpace(lines[a-1]),"{") ||
    strings.TrimSpace(lines[b-1])!="}" {continue}
   v.Hidden=append(v.Hidden,[2]int{a+1,b-1})
   for i:=a+1;i<b;i++ {lines[i-1]=""}
   lines[a]="/* body omitted */"
  }
 }
 for i,s:=range lines {
  if !protected[i+1] {lines[i]=strings.TrimLeft(s," \t")}
 }
 v.Text=strings.Join(lines,"\n")
 if !excerpt && !reflect.DeepEqual(tokens(raw),tokens(v.Text)) {return fallback}
 if _,err:=parser.ParseFile(token.NewFileSet(),"input.go",v.Text,parser.SkipObjectResolution);err!=nil{return fallback}
 return v
}

func main(){
 var raw string
 if err:=json.NewDecoder(os.Stdin).Decode(&raw);err!=nil && err!=io.EOF {os.Exit(1)}
 json.NewEncoder(os.Stdout).Encode([]View{project(raw,false),project(raw,true)})
}
