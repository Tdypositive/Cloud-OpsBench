"""Normalize the frozen native structured-review wire alias before accounting.

No policy or algorithm changes. Do not accept generic token parameters,
response types, shapes, or review permission outside the combined arm.
"""
def normalize(payload,arm):
    if not isinstance(payload,dict) or "max_completion_tokens" not in payload:
        return payload
    n=payload["max_completion_tokens"]
    if (arm!="native_cdea_asrs" or "max_tokens" in payload or type(n) is not int or n!=16384
            or payload.get("response_format")!={"type":"json_object"}):
        raise ValueError("Unapproved review output alias")
    copied=dict(payload)
    copied["max_tokens"]=copied.pop("max_completion_tokens")
    return copied


def adapt_staged_guard(text):
    old='        allow(payload,self.order[i][1])'
    if text.count(old)!=1 or text.count("    def account(self,i,payload,send,*,retry_count):")!=1:
        raise ValueError("Unexpected combined review wire policy")
    code='''        from night_asrs_review_wire import normalize
        try:
            payload=normalize(payload,self.order[i][1])
        except ValueError as e:
            raise Denied("Review alias rejected before reservation") from e
        allow(payload,self.order[i][1])'''
    return text.replace(old,code)
