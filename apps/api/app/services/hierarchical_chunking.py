"""Source-aware chunking for normalized extraction results."""
from dataclasses import dataclass
from functools import lru_cache
import re

import tiktoken


@lru_cache(maxsize=1)
def _encoding():
    return tiktoken.get_encoding("cl100k_base")


def tokens(text):
    return len(_encoding().encode_ordinary(text))


@dataclass(frozen=True)
class ChunkConfig:
    parent: int = 1500
    child: int = 500
    overlap: int = 64

    def __post_init__(self):
        if not 100 <= self.child <= self.parent <= 2000 or not 0 <= self.overlap < self.child // 2:
            raise ValueError("Invalid hierarchical chunk limits")

    @property
    def version(self):
        return f"hierarchical-v1:cl100k_base:{self.parent}:{self.child}:{self.overlap}"


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_LIST = re.compile(r"^\s*(?:[-*+] |\d+[.)] )")


def _markdown_sections(text):
    headings, units, paragraph = [], [], []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        heading = _HEADING.match(line)
        fence = _FENCE.match(line)
        table = (i+1 < len(lines) and "|" in line
                 and re.fullmatch(r"[| :\-]+",lines[i+1].strip())
                 and "---" in lines[i+1])
        if not line.strip() or heading or fence or table or _LIST.match(line):
            if paragraph:
                units.append(("text","\n".join(paragraph),{}))
                paragraph = []
        if heading:
            if units:
                yield {"headings":[title for _,title in headings]},units
            level,title = len(heading[1]),heading[2]
            headings = [(depth,name) for depth,name in headings if depth < level]+[(level,title)]
            units = [("heading",line,{})]
        elif fence:
            end = i+1
            closing = re.compile(r"^\s*"+re.escape(fence[1][0])+r"{"+str(len(fence[1]))+r",}\s*$")
            while end < len(lines) and not closing.match(lines[end]):
                end += 1
            units.append(("code","\n".join(lines[i:end+1]),{}))
            i = end
        elif table:
            end = i+2
            while end < len(lines) and "|" in lines[end] and lines[end].strip():
                end += 1
            units.append(("table","\n".join(lines[i:end]),{}))
            i = end-1
        elif _LIST.match(line):
            end = i+1
            while end < len(lines) and lines[end].startswith(("  ","\t")) and not _LIST.match(lines[end]):
                end += 1
            units.append(("list_item","\n".join(lines[i:end]),{}))
            i = end-1
        elif line.strip():
            paragraph.append(line)
        i += 1
    if paragraph:
        units.append(("text","\n".join(paragraph),{}))
    if units:
        yield {"headings":[title for _,title in headings]},units


def _table(structure):
    headers = structure.get("headers") or []
    rows = structure.get("rows") or []
    if not headers and rows:
        headers,rows = rows[0],rows[1:]
    if not headers:
        return ""
    def row(cells):
        return "| "+" | ".join(str(cell).replace("|",r"\|").replace("\n"," ") for cell in cells)+" |"
    return "\n".join([row(headers),row(["---"]*len(headers)),*(row(cells) for cells in rows)])


def _sections(document, fallback):
    blocks = document.get("blocks") or []
    source = document.get("source") or {}
    if source.get("type") in {"webpage","text"}:
        for block in blocks or [{"text":fallback}]:
            yield from _markdown_sections(block.get("text") or "")
        return
    profile = source.get("metadata",{}).get("profile") or {}
    bio = source.get("metadata",{}).get("bio")
    if profile:
        description = "\n".join(str(value) for value in (profile.get("name"),profile.get("handle"),bio) if value)
        if description:
            yield {"profile":profile},[("profile",description,{})]
    if not blocks:
        if not profile and fallback:
            yield from _markdown_sections(fallback)
        return
    headings, current, units = [], {}, []
    for block in blocks:
        kind = block["kind"]
        structure = block.get("structure") or {}
        text = block.get("text") or ""
        locator = {"block":block["ordinal"],"origin":block["origin"]}
        locator.update({key:structure[key] for key in ("page","slide","chapter","sheet","ocr_block","ocr_paragraph",
                         "ocr_line","bbox","coordinates","source") if structure.get(key) is not None})
        if kind=="post":
            if units:
                yield current,units
                units=[]
            post = {"post_id":structure.get("id"),"post_url":structure.get("url"),
                    "published_at":structure.get("published_at"),"profile":profile}
            pieces = [("post",text,locator)] if text else []
            transcript = (block.get("transcript") or {}).get("value")
            if isinstance(transcript,dict):
                transcript = transcript.get("data",transcript)
            if isinstance(transcript,dict):
                transcript = transcript.get("segments") or transcript.get("text") or transcript.get("transcript")
            if isinstance(transcript,list):
                for entry in transcript:
                    if isinstance(entry,dict) and entry.get("text"):
                        times = {key:entry[key] for key in ("start","end","startTime","endTime","timestamp","startMs","endMs","offset","duration") if key in entry}
                        pieces.append(("transcript",entry["text"],{**locator,**times,"origin":"transcribed"}))
            elif isinstance(transcript,str) and transcript:
                pieces.append(("transcript",transcript,{**locator,"origin":"transcribed"}))
            if pieces:
                yield post,pieces
            continue
        page = {key:locator[key] for key in ("page","slide","chapter","sheet") if key in locator}
        section = {**page,"headings":headings.copy()}
        if units and (section!=current or kind=="heading"):
            yield current,units
            units=[]
        if kind=="heading":
            headings = [text]
            section = {**page,"headings":headings.copy()}
        current = section
        text = _table(structure) if kind=="table" else text
        if text.strip():
            units.append((kind,text,locator))
    if units:
        yield current,units


def _split_at_limit(text, limit, overlap=0):
    # Split on Unicode character boundaries. Retokenize each emitted span.
    start = 0
    while start < len(text):
        low,high = start+1,min(len(text),start+12*limit)
        while low < high:
            mid = (low+high+1)//2
            if tokens(text[start:mid])<=limit:
                low=mid
            else:
                high=mid-1
        end = low
        yield text[start:end]
        if end==len(text):
            break
        if overlap:
            tail = _encoding().decode_bytes(_encoding().encode_ordinary(text[start:end])[-overlap:])
            start = max(start+1,end-len(tail.decode("utf-8",errors="ignore")))
        else:
            start = end


def _pieces(kind,text,limit,overlap):
    if tokens(text)<=limit:
        yield text
    elif kind=="table" and "\n" in text:
        header,separator,*rows=text.splitlines()
        prefix=header+"\n"+separator
        if not rows or tokens(prefix)>limit//2:
            yield from _split_at_limit(text,limit)
            return
        group=prefix
        for row in rows:
            if tokens(group+"\n"+row)<=limit:
                group+="\n"+row
                continue
            if group!=prefix:
                yield group
            if tokens(prefix+"\n"+row)<=limit:
                group=prefix+"\n"+row
            else:
                for part in _split_at_limit(row,limit-tokens(prefix)-3):
                    yield prefix+"\n"+part
                group=prefix
        if group!=prefix:
            yield group
    elif kind in {"code","list_item","heading"}:
        yield from _split_at_limit(text,limit)
    else:
        sentences = re.split(r"(?<=[.!?。！？])(?=\s)",text)
        group=""
        for sentence in sentences:
            if tokens(group+sentence)<=limit:
                group+=sentence
                continue
            if group.strip():
                yield group.strip()
            if tokens(sentence)<=limit:
                group=sentence
            else:
                yield from _split_at_limit(sentence,limit,overlap)
                group=""
        if group.strip():
            yield group.strip()


def build_chunks(document, fallback, config=ChunkConfig()):
    rows=[]
    for section,units in _sections(document or {},fallback):
        children=[]
        for kind,content,locator in units:
            for piece in _pieces(kind,content,config.child,config.overlap):
                if not piece.strip():
                    continue
                if children and tokens(children[-1][0]+"\n\n"+piece)<=config.child:
                    previous,locations=children[-1]
                    children[-1]=(previous+"\n\n"+piece,locations+[locator])
                else:
                    children.append((piece,[locator]))
        groups=[]
        for child in children:
            if groups and tokens("\n\n".join([text for text,_ in groups[-1]]+[child[0]]))<=config.parent:
                groups[-1].append(child)
            else:
                groups.append([child])
        hierarchical=len(children)>1
        for group in groups:
            parent=None
            if hierarchical:
                parent=len(rows)
                content="\n\n".join(text for text,_ in group)
                rows.append({"ordinal":parent,"kind":"parent","text":content,"token_count":tokens(content),
                             "locator":section})
            offset=0
            for content,locations in group:
                rows.append({"ordinal":len(rows),"kind":"child","text":content,"token_count":tokens(content),
                             "parent_ordinal":parent,"start_offset":offset,"end_offset":offset+len(content),
                             "locator":{**section,"blocks":locations}})
                offset+=len(content)+2
    return rows
