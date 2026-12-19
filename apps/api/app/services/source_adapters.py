"""Keep original provider payloads while exposing stable source metadata and text."""
import json
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit


class _PageMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = {}
        self._json_ld = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta":
            name = (values.get("property") or values.get("name") or values.get("itemprop") or "").lower()
            if name and values.get("content"):
                self.fields.setdefault(name,values["content"])
        elif tag == "link" and "canonical" in (values.get("rel") or "").lower().split():
            if values.get("href"):
                self.fields.setdefault("canonicalUrl",values["href"])
        elif tag == "script" and (values.get("type") or "").lower()=="application/ld+json":
            self._json_ld = []

    def handle_data(self, data):
        if self._json_ld is not None:
            self._json_ld.append(data)

    def handle_endtag(self, tag):
        if tag!="script" or self._json_ld is None:
            return
        try:
            value=json.loads("".join(self._json_ld))
        except (ValueError,RecursionError):
            value=None
        self._json_ld=None
        candidates=value if isinstance(value,list) else [value]
        for entry in candidates:
            if isinstance(entry,dict) and isinstance(entry.get("@graph"),list):
                candidates.extend(entry["@graph"])
            if not isinstance(entry,dict):
                continue
            author=entry.get("author")
            authors=author if isinstance(author,list) else [author]
            names=[item.get("name") if isinstance(item,dict) else item for item in authors]
            name=", ".join(item for item in names if isinstance(item,str))
            if name:
                self.fields.setdefault("author",name)
            if isinstance(entry.get("datePublished"),str):
                self.fields.setdefault("datepublished",entry["datePublished"])


def _first(row, *keys):
    for key in keys:
        if row.get(key) is not None and row[key] != "":
            return row[key]
    return None


def webpage_source(output: dict, original_url: str) -> dict:
    data = output.get("data")
    page = data if isinstance(data,dict) else output
    metadata = page.get("metadata")
    metadata = metadata if isinstance(metadata,dict) else {}
    parser = _PageMetadata()
    html = page.get("html") or page.get("rawHtml")
    if isinstance(html,str):
        parser.feed(html[:250_000])
    fields = {**parser.fields,**metadata,**page}
    canonical = urljoin(page.get("url") or original_url,_first(fields,"canonicalUrl","canonicalURL","canonical_url","url","sourceURL") or original_url)
    return {"original_url":original_url,"canonical_url":canonical,
            "domain":urlsplit(canonical).hostname,"title":_first(fields,"title","ogTitle","og:title"),
            "author":_first(fields,"author","article:author","byline","dc.creator"),
            "published_at":_first(fields,"publishedAt","publishedTime","published_at","publicationDate","article:published_time","datepublished","dc.date","date"),
            "description":_first(fields,"description","ogDescription","og:description"),
            "language":fields.get("language")}


def _person(row):
    if not isinstance(row,dict):
        return {}
    return {key:value for key,value in {
        "id":_first(row,"id","userId","profileId","pk"),
        "handle":_first(row,"handle","username","publicIdentifier","screenName"),
        "name":_first(row,"displayName","name","fullName","full_name"),
        "url":_first(row,"url","profileUrl","linkedinUrl"),
    }.items() if value is not None}


def _social_post(row, platform, profile=None):
    raw_author = _first(row,"author","user","owner","profile")
    author = _person(raw_author)
    if not author:
        author = _person({"id":_first(row,"authorId","userId"),
                          "handle":_first(row,"authorUsername","authorHandle") or (raw_author if platform=="instagram" and isinstance(raw_author,str) else None),
                          "name":_first(row,"authorName","authorDisplayName","displayName") or (raw_author if isinstance(raw_author,str) else None),
                          "url":row.get("authorUrl")})
    if not author and profile:
        author = profile
    metrics = {}
    for key in ("metrics","engagement"):
        if isinstance(row.get(key),dict):
            metrics.update(row[key])
    metrics.update(row)
    stats = {key:value for key,value in {
        "likes":_first(metrics,"likes","likesCount","likeCount","reactionCount","reactions","like_count","favorite_count"),
        "comments":_first(metrics,"comments","commentsCount","commentCount","replies","replyCount","comment_count","reply_count"),
        "shares":_first(metrics,"shares","shareCount","reposts","repostCount","retweets","retweetCount","retweet_count"),
        "views":_first(metrics,"views","viewCount","viewsCount","playCount","view_count","displayedViews"),
        "quotes":_first(metrics,"quotes","quoteCount"),
        "bookmarks":_first(metrics,"bookmarks","bookmarkCount","saves"),
    }.items() if isinstance(value,(int,float)) and not isinstance(value,bool)}
    identifier = _first(row,"id","postId","tweetId","shortcode","pk")
    url = _first(row,"url","postUrl","tweetUrl","link","permalink")
    if not url and platform=="x" and identifier and author.get("handle"):
        url=f"https://x.com/{author['handle']}/status/{identifier}"
    if not url and platform=="instagram" and row.get("shortcode"):
        url=f"https://www.instagram.com/p/{row['shortcode']}/"
    text = _first(row,"text","fullText","caption","content","description","commentary")
    if isinstance(text,dict):
        text=text.get("text")
    return {"id":identifier,"url":url,"author":author,
            "published_at":_first(row,"publishedAt","postedAt","createdAt","createdUtc","timestamp","takenAt"),
            "metrics":stats,"text":text if isinstance(text,str) else None,"transcript":row.get("transcript")}


def social_source(output: dict, url: str, is_profile: bool) -> dict:
    host=(urlsplit(url).hostname or "").lower()
    platform="linkedin" if host=="linkedin.com" or host.endswith(".linkedin.com") else "x" if host in {"x.com","www.x.com","twitter.com","www.twitter.com"} else "instagram"
    if is_profile:
        profile_data=output.get("profile",{}).get("data",{})
        profile=_person(profile_data)
        if not profile.get("url"):
            profile["url"]=url
        rows=output.get("posts",{}).get("data",[])
        posts=[_social_post(row,platform,profile) for row in rows if isinstance(row,dict)]
        bio=_first(profile_data,"bio","about","description","headline") if isinstance(profile_data,dict) else None
        return {"platform":platform,"profile":profile,"bio":bio,"posts":posts}
    row=output.get("data",output)
    post=_social_post(row if isinstance(row,dict) else {},platform)
    post["url"]=post["url"] or url
    if output.get("transcript") is not None:
        post["transcript"]=output["transcript"]
    return {"platform":platform,"posts":[post]}


def normalized_social_text(source: dict) -> str:
    profile=source.get("profile") or {}
    parts=[profile.get("name"),profile.get("handle"),source.get("bio")]
    for post in source.get("posts",[]):
        parts.extend([post.get("text"),post.get("url")])
        transcript=post.get("transcript")
        if isinstance(transcript,dict):
            transcript=transcript.get("data",transcript)
        if isinstance(transcript,dict):
            transcript=_first(transcript,"text","transcript","caption")
        parts.append(transcript)
    return "\n\n".join(part for part in parts if isinstance(part,str) and part.strip())
