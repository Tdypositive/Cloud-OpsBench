package main

import (
 "strings"
 "testing"
)

const caller = `package example
func fetch(name string){
 name = ""
 client.FetchBook(ctx, &pkg.Query{Name:name})
}`
const server = `package backend
func (s *service) FetchBook(ctx Context, q *api.Query){
 key:=q.Name
 key=""
 if key==row.Name {return}
}`

func TestPair(t *testing.T) {
 normalCaller:=strings.Replace(caller,"name = \"\"","",1)
 normalServer:=strings.Replace(server,"key=\"\"","",1)
 for _,tc:=range []struct{c,s,want string}{
  {caller,normalServer,"caller"},
  {normalCaller,server,"server"},
  {normalCaller,normalServer,"no_unique_reset"},
  {caller,server,"no_unique_reset"},
  {caller,strings.Replace(normalServer,"q.Name","q.Code",1),"no_unique_link"},
  {caller,strings.Replace(normalServer,"FetchBook","SaveBook",1),"no_unique_link"},
  {caller,strings.Replace(normalServer,"api.Query","api.Other",1),"no_unique_link"},
  {caller,"invalid","parse_failed"},
  {strings.Replace(caller,"client.","name=backup; client.",1),normalServer,"no_unique_reset"},
  {strings.Replace(caller,"name =","// name =",1),normalServer,"no_unique_reset"},
  {normalCaller,strings.Replace(server,"if key","key=other; if key",1),"no_unique_link"},
 } {
  got:=inspect(Input{tc.c,tc.s,[]string{"book"}})
  if got.Status!=tc.want {t.Errorf("want %s got %s",tc.want,got.Status)}
 }
}
