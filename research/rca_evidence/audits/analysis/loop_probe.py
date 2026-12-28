"""Offline lexical review cues only, never an execution or defect claim."""
import ast
import re
from pathlib import PurePosixPath
from pygments import lex
from pygments.lexers import get_lexer_by_name
from pygments.token import Comment, String, Error

CLOCK = re.compile(r'\b(?:nanoTime|currentTimeMillis|Now|Since|Until|ElapsedMilliseconds|ElapsedTicks|Stopwatch|UtcNow|perf_counter|monotonic|time_ns|time|now|hrtime)\b')
READ = re.compile(r'\b(?:readFileSync|readFile|ReadFile|ReadAllBytes|ReadAllText|readAllBytes|readAllLines|readString|ReadAll|read_bytes|read_text|readlines|read|Read|OpenRead|open|FileInputStream|FileReader)\s*\(')
LARGE = re.compile(r'(?<![\w.])\d{5,}(?![\w.])')
LANG = {".cs":"csharp",".go":"go",".js":"javascript",".java":"java"}


def tags(header, body):
    result = {"loop"}
    if CLOCK.search(header):
        result.add("clock_header")
    if LARGE.search(header.replace("_","")):
        result.add("large_literal_header")
    if READ.search(body):
        result.add("read_like_call")
    return result


def scan(path, source, *, include_writes=False):
    ext = PurePosixPath(path).suffix
    result = set()
    if ext == ".py":
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return None
        for node in ast.walk(tree):
            if isinstance(node,(ast.For,ast.While,ast.AsyncFor)):
                head = node.test if isinstance(node,ast.While) else node.iter
                # Exclude quoted text from both the condition and call names.
                symbols = [n.id for n in ast.walk(head) if isinstance(n,ast.Name)]
                symbols += [n.attr for n in ast.walk(head) if isinstance(n,ast.Attribute)]
                symbols += [str(n.value) for n in ast.walk(head)
                            if isinstance(n,ast.Constant) and type(n.value) is int]
                calls = [ast.unparse(n.func)+"(" for stmt in node.body
                         for n in ast.walk(stmt) if isinstance(n,ast.Call)
                         and isinstance(n.func,(ast.Name,ast.Attribute))]
                result.update(tags(" ".join(symbols)," ".join(calls)))
        return result
    if ext not in LANG:
        return None
    chunks = []
    for kind, part in lex(source,get_lexer_by_name(LANG[ext])):
        if kind in Error:
            return None
        chunks.append(" " if kind in Comment or kind in String else part)
    text = "".join(chunks)
    stack, ends = [], {}
    for i,char in enumerate(text):
        if char == "{":
            stack.append(i)
        elif char == "}":
            if not stack:
                return None
            ends[stack.pop()] = i
    if stack:
        return None
    for m in re.finditer(r"\b(?:for|while|foreach)\b([^{}]*)\{",text):
        header = m[1].strip()
        if ext != ".go" and not (header.startswith("(") and header.endswith(")")):
            continue
        body=text[m.end():ends[m.end()-1]]
        result.update(tags(header,body))
        if include_writes and ext==".go" and re.search(r"\b(?:Write|WriteFile|WriteString|WriteAt)\s*\(",body):
            result.add("write_like_call")
    return result


def cues(files):
    if not files:
        return None
    results = [scan(p,s) for p,s in files.items()]
    return None if None in results else set().union(*results)
