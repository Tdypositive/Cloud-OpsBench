import sys,types
class Disabled:
 def __init__(self,*a,**kw): raise RuntimeError("offline mode")
sys.modules['openai']=types.SimpleNamespace(OpenAI=Disabled,APIStatusError=RuntimeError, APIConnectionError=ConnectionError)
