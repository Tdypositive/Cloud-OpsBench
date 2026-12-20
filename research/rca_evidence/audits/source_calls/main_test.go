package main
import "testing"

func TestCalls(t *testing.T){
 source:="package demo; func (s *Service) LookupItem(){ s.parse() }; func(s *Service) parse(){ readIndex() }; func other(){unrelated()}"
 extra:="package demo; func readIndex(){ fill() }; func fill(){for {items=append(items,x)}}"
 run:=func(s,e string) Report{return analyze(Input{s,e,[]string{"item"}})}
 first:=run(source,"")
 if len(first.Missing)!=1 || first.Missing[0]!="readIndex"{t.Fatal(first)}
 both:=run(source,extra)
 if len(both.Linked)!=1 || len(both.AppendLines)!=1{t.Fatal(both)}
 for _,wrong:=range []string{"package other; func readIndex(){}","package demo; func unrelated(){}","bad"}{
  if len(run(source,wrong).Linked)!=0{t.Fatal(wrong)}
 }
 if len(run("package demo;func LookupItem(){other.readIndex(); _=func(){readIndex()}}",extra).Linked)!=0{t.Fatal("unrelated call")}
 if len(run(source,"package demo; func readIndex(){for {a=append(b,x)}}").AppendLines)!=0{t.Fatal("different receiver")}
}

func TestFixedWait(t *testing.T){
 for _,tc:=range []struct{body string; want int}{
  {"clk.Sleep(clk.Millisecond*clk.Duration(73))",1},
  {"clk.Sleep(2*clk.Second)",1},
  {"clk.Sleep(0*clk.Second)",0},
  {"clk.Sleep(config*clk.Second)",0},
  {"clk:=other;clk.Sleep(2*clk.Second)",0},
  {"_ = func(){clk.Sleep(2*clk.Second)}",0},
  {"// clk.Sleep(2*clk.Second)\n",0},
  {"other.Sleep(2*clk.Second)",0},
 }{
  src:="package x; import clk \"time\"; func LookupItem(){work()};func work(){"+tc.body+"};func startup(){clk.Sleep(5*clk.Second)}"
  r:=analyze(Input{src,"",[]string{"item"}})
  if r.Status!="static_only" || len(r.SleepLines)!=tc.want{t.Fatal(tc,r)}
 }
}
