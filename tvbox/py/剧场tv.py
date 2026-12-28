import json
import math
import re

import requests
import urllib3
from bs4 import BeautifulSoup

from base.spider import Spider

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class Spider(Spider):
  HOST = "https://www.juchangtv.cc"
  UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
  )

  CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "电视剧"},
    {"type_id": "3", "type_name": "综艺"},
    {"type_id": "4", "type_name": "动漫"},
    {"type_id": "20", "type_name": "纪录片"},
    {"type_id": "36", "type_name": "短剧"},
    {"type_id": "38", "type_name": "体育"},
  ]

  TYPES = {
    "1": [("全部", ""), ("喜剧", "喜剧"), ("爱情", "爱情"), ("恐怖", "恐怖"), ("动作", "动作"), ("科幻", "科幻"), ("剧情", "剧情"), ("战争", "战争"), ("警匪", "警匪"), ("犯罪", "犯罪"), ("动画", "动画"), ("奇幻", "奇幻"), ("武侠", "武侠"), ("冒险", "冒险"), ("枪战", "枪战"), ("悬疑", "悬疑"), ("惊悚", "惊悚"), ("经典", "经典"), ("青春", "青春"), ("文艺", "文艺"), ("微电影", "微电影"), ("古装", "古装"), ("历史", "历史"), ("运动", "运动"), ("农村", "农村"), ("儿童", "儿童"), ("网络电影", "网络电影")],
    "2": [("全部", ""), ("古装", "古装"), ("言情", "言情"), ("家庭", "家庭"), ("犯罪", "犯罪"), ("科幻", "科幻"), ("武侠", "武侠"), ("战争", "战争"), ("喜剧", "喜剧"), ("悬疑", "悬疑"), ("都市", "都市"), ("历史", "历史"), ("谍战", "谍战"), ("军旅", "军旅"), ("奇幻", "奇幻"), ("偶像", "偶像"), ("律政", "律政")],
    "3": [("全部", ""), ("真人秀", "真人秀"), ("脱口秀", "脱口秀"), ("选秀", "选秀"), ("晚会", "晚会"), ("访谈", "访谈"), ("美食", "美食"), ("旅游", "旅游"), ("音乐", "音乐"), ("文化", "文化")],
    "4": [("全部", ""), ("热血", "热血"), ("搞笑", "搞笑"), ("恋爱", "恋爱"), ("机战", "机战"), ("校园", "校园"), ("魔法", "魔法"), ("冒险", "冒险"), ("竞技", "竞技"), ("治愈", "治愈"), ("推理", "推理"), ("科幻", "科幻"), ("奇幻", "奇幻")],
    "20": [("全部", ""), ("历史", "历史"), ("自然", "自然"), ("社会", "社会"), ("军事", "军事"), ("科技", "科技"), ("人文", "人文"), ("探案", "探案"), ("美食", "美食")],
    "36": [("全部", ""), ("古装", "古装"), ("重生", "重生"), ("甜宠", "甜宠"), ("逆袭", "逆袭"), ("穿越", "穿越"), ("战神", "战神"), ("神豪", "神豪"), ("都市", "都市"), ("玄幻", "玄幻"), ("搞笑", "搞笑"), ("反转爽文", "反转爽文")],
    "38": [("全部", ""), ("足球", "足球"), ("篮球", "篮球"), ("网球", "网球"), ("台球", "台球"), ("乒乓球", "乒乓球"), ("F1", "F1"), ("综合", "综合"), ("其他", "其他")],
  }

  AREAS = [("全部", ""), ("大陆", "大陆"), ("香港", "香港"), ("台湾", "台湾"), ("美国", "美国"), ("韩国", "韩国"), ("日本", "日本"), ("英国", "英国"), ("泰国", "泰国")]
  YEARS = [("全部", ""), ("2026", "2026"), ("2025", "2025"), ("2024", "2024"), ("2023", "2023"), ("2022", "2022"), ("2021", "2021"), ("2020", "2020")]
  SORTS = [("时间", "time"), ("人气", "hits")]

  def getName(self):
    return "剧场tv"

  def init(self, extend=""):
    self.host = self.HOST
    if extend:
      text = str(extend).strip()
      if text.startswith("http"):
        self.host = text.rstrip("/")
      else:
        site = (json.loads(text).get("site") or "").strip()
        if site:
          self.host = site.rstrip("/")
    self._session = requests.Session()
    self._headers = {
      "User-Agent": self.UA,
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
      "Accept-Language": "zh-CN,zh;q=0.9",
      "Referer": self.host + "/",
    }
    self._homeHtml = None

  def isVideoFormat(self, url):
    return bool(re.search(r"\.(m3u8|mp4|flv)(\?|$)", str(url), re.I))

  def manualVideoCheck(self):
    return False

  def destroy(self):
    pass

  def homeContent(self, filter):
    html = self._getHomeHtml()
    return {
      "class": [dict(item) for item in self.CLASSES],
      "filters": self._buildFilters() if filter else {},
      "list": self._parseList(html, limit=20),
    }

  def homeVideoContent(self):
    html = self._getHomeHtml()
    return {"list": self._parseList(html, limit=40)}

  def categoryContent(self, tid, pg, filter, extend):
    page = self._parsePage(pg)
    params = extend or {}
    filterParams = {}
    for key in ("class", "area", "year", "by"):
      value = params.get(key)
      if value:
        filterParams[key] = str(value)

    if filterParams:
      url = f"{self.host}/t/{tid}/s/"
    else:
      url = f"{self.host}/t/{tid}/"
    query = dict(filterParams)
    if page > 1:
      query["page"] = str(page)

    html = self._getHtml(url, params=query if query else None)
    videos = self._parseList(html)
    total = self._parseTotal(html) or len(videos)
    pageSize = len(videos) or 20
    pageCount = max(1, math.ceil(total / pageSize))
    return {
      "list": videos,
      "page": page,
      "pagecount": pageCount,
      "limit": pageSize,
      "total": total,
    }

  def searchContent(self, key, quick, pg="1"):
    html = self._getHtml(f"{self.host}/search", params={"wd": str(key or "")})
    videos = self._parseSearch(html)
    return {
      "list": videos,
      "page": 1,
      "pagecount": 1,
      "limit": len(videos),
      "total": len(videos),
    }

  def detailContent(self, ids):
    rawId = str(ids[0]).strip() if ids else ""
    if not rawId:
      return {"list": []}
    slug = rawId.rstrip("/").split("/")[-1]
    if slug.endswith(".html"):
      slug = slug[:-5]

    html = self._getHtml(f"{self.host}/v/{slug}.html")
    catalog = self._extractCatalog(html)
    if not catalog:
      return {"list": []}

    soup = BeautifulSoup(html, "html.parser")
    meta = {}
    for li in soup.select("li.detail-meta-item"):
      label = li.select_one(".detail-meta-label")
      value = li.select_one(".detail-meta-value")
      if label and value:
        meta[label.get_text(strip=True)] = value.get_text(strip=True)

    titleEl = soup.select_one("h1.detail-title")
    vodName = titleEl.get_text(strip=True) if titleEl else ""
    picEl = soup.select_one('meta[property="og:image"]')
    vodPic = picEl.get("content", "").strip() if picEl else ""
    descEl = soup.select_one("p.vod-detail-desc")
    vodContent = ""
    if descEl:
      for em in descEl.select("em"):
        em.decompose()
      vodContent = descEl.get_text(" ", strip=True)
    scoreEl = soup.select_one(".detail-score")
    vodScore = scoreEl.get_text(strip=True) if scoreEl else ""
    if vodScore == "暂无":
      vodScore = ""
    vodClass = "/".join(
      a.get_text(strip=True)
      for a in soup.select(".detail-tag a[href*='class=']")
      if a.get_text(strip=True)
    )

    playFrom, playUrl = self._buildPlayList(catalog)
    vod = {
      "vod_id": slug,
      "vod_name": vodName,
      "vod_pic": vodPic,
      "vod_remarks": meta.get("状态", ""),
      "vod_year": meta.get("上映时间", ""),
      "vod_area": meta.get("地区", ""),
      "vod_actor": meta.get("主演", ""),
      "vod_director": meta.get("导演", ""),
      "vod_content": vodContent,
      "vod_score": vodScore,
      "vod_class": vodClass,
      "vod_play_from": "$$$".join(playFrom),
      "vod_play_url": "$$$".join(playUrl),
    }
    return {"list": [vod]}

  def playerContent(self, flag, id, vipFlags):
    playId = str(id or "")
    if self.isVideoFormat(playId):
      return {"parse": 0, "url": playId, "header": self._buildPlayHeaders()}

    parts = playId.split("|")
    if len(parts) != 3:
      raise ValueError(f"剧场tv 播放参数无效: {playId}")
    vodId, lineId, urlId = parts
    ticketBody = {
      "vod_id": int(vodId),
      "line_id": int(lineId),
      "url_id": int(urlId),
      "source_vod_id": int(vodId),
    }
    ticket = self._postJson(f"/api/v2/vods/{vodId}/play/ticket", ticketBody)
    token = str(ticket.get("token") or "")
    if not token:
      raise RuntimeError(f"剧场tv ticket 未返回 token: {ticket}")

    resolved = self._postJson("/api/v2/play/resolve", {"token": token})
    playUrl = str(resolved.get("play_url") or "").strip()
    if not playUrl:
      raise RuntimeError(f"剧场tv resolve 未返回 play_url: {resolved}")
    return {"parse": 0, "url": playUrl, "header": self._buildPlayHeaders()}

  def _getHomeHtml(self):
    if self._homeHtml is None:
      self._homeHtml = self._getHtml(self.host + "/")
    return self._homeHtml

  def _getHtml(self, url, params=None):
    rsp = self._session.get(url, params=params, headers=self._headers, timeout=20, verify=False)
    rsp.encoding = "utf-8"
    if rsp.status_code != 200:
      raise RuntimeError(f"剧场tv 请求失败: {rsp.url} status={rsp.status_code}")
    return rsp.text

  def _postJson(self, path, payload):
    headers = dict(self._headers)
    headers.update({
      "Accept": "application/json, text/plain, */*",
      "Content-Type": "application/json",
      "Origin": self.host,
      "Referer": self.host + "/",
    })
    rsp = self._session.post(f"{self.host}{path}", json=payload, headers=headers, timeout=20, verify=False)
    rsp.encoding = "utf-8"
    if rsp.status_code != 200:
      raise RuntimeError(f"剧场tv 接口请求失败: {path} status={rsp.status_code}")
    data = rsp.json()
    if data.get("code") != 0:
      raise RuntimeError(f"剧场tv 接口错误: {path} payload={payload} resp={data}")
    return data.get("data") or {}

  def _buildFilters(self):
    areaValues = [{"n": name, "v": value} for name, value in self.AREAS]
    yearValues = [{"n": name, "v": value} for name, value in self.YEARS]
    sortValues = [{"n": name, "v": value} for name, value in self.SORTS]
    filters = {}
    for category in self.CLASSES:
      tid = category["type_id"]
      typeValues = [{"n": name, "v": value} for name, value in self.TYPES.get(tid, [])]
      filters[tid] = [
        {"key": "class", "name": "类型", "value": typeValues},
        {"key": "area", "name": "地区", "value": areaValues},
        {"key": "year", "name": "年份", "value": yearValues},
        {"key": "by", "name": "排序", "value": sortValues},
      ]
    return filters

  def _parseList(self, html, limit=0):
    soup = BeautifulSoup(html, "html.parser")
    videos = []
    seen = set()
    for item in soup.select("div.vod-item"):
      link = item.select_one(".vod-item-cover a[href^='/v/']") or item.select_one("a[href^='/v/']")
      if not link:
        continue
      vodId = self._extractVodId(link.get("href", ""))
      if not vodId or vodId in seen:
        continue
      seen.add(vodId)
      title = link.get("title") or ""
      if not title:
        titleEl = item.select_one(".vod-item-title")
        title = titleEl.get_text(strip=True) if titleEl else ""
      imgEl = item.select_one(".ewave-img-wrapper")
      pic = str(imgEl.get("data-original") or "") if imgEl else ""
      if not pic:
        img = item.select_one("img")
        pic = str(img.get("src") or "") if img else ""
      statusEl = item.select_one(".vod-item-status")
      remark = statusEl.get_text(strip=True) if statusEl else ""
      videos.append({
        "vod_id": vodId,
        "vod_name": title.strip(),
        "vod_pic": pic.strip(),
        "vod_remarks": remark.strip(),
      })
      if limit and len(videos) >= limit:
        break
    return videos

  def _parseSearch(self, html):
    soup = BeautifulSoup(html, "html.parser")
    videos = []
    seen = set()
    for item in soup.select("div.search-item"):
      link = item.select_one("a.search-item-cover[href^='/v/']") or item.select_one("a[href^='/v/']")
      if not link:
        continue
      vodId = self._extractVodId(link.get("href", ""))
      if not vodId or vodId in seen:
        continue
      seen.add(vodId)
      title = link.get("title") or ""
      if not title:
        titleEl = item.select_one(".search-item-title a")
        title = titleEl.get_text(strip=True) if titleEl else ""
      imgEl = item.select_one(".ewave-img-wrapper")
      pic = str(imgEl.get("data-original") or "") if imgEl else ""
      yearEl = item.select_one(".search-item-title small")
      remark = yearEl.get_text(strip=True) if yearEl else ""
      videos.append({
        "vod_id": vodId,
        "vod_name": title.strip(),
        "vod_pic": pic.strip(),
        "vod_remarks": remark.strip(),
      })
    return videos

  def _extractCatalog(self, html):
    blocks = re.findall(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html, re.S)
    for block in blocks:
      if '"lines"' in block and '"vod_id"' in block:
        data = json.loads(block)
        if isinstance(data, dict) and isinstance(data.get("lines"), list):
          return data
    return None

  def _buildPlayList(self, catalog):
    playFrom, playUrl = [], []
    usedNames = set()
    vodId = catalog.get("vod_id")
    for index, line in enumerate(catalog.get("lines") or [], 1):
      episodes = line.get("episodes") or []
      if not episodes:
        continue
      status = line.get("line_status")
      if status not in (None, 1, "1"):
        continue
      name = str(line.get("source_label") or line.get("play_from") or f"线路{index}").strip()
      if name in usedNames:
        alt = str(line.get("play_from") or "").strip()
        candidate = f"{name}·{alt}" if alt and alt != name else f"{name}·{index}"
        if candidate in usedNames:
          candidate = f"{name}·{index}"
        name = candidate
      usedNames.add(name)

      lineId = line.get("line_id")
      epItems = []
      for epIndex, ep in enumerate(episodes, 1):
        epName = str(ep.get("episode_name") or f"第{epIndex}集").strip()
        epItems.append(f"{epName}${vodId}|{lineId}|{ep.get('url_id')}")
      playFrom.append(name)
      playUrl.append("#".join(epItems))
    return playFrom, playUrl

  def _buildPlayHeaders(self):
    return {"User-Agent": self.UA, "Referer": self.host + "/"}

  @staticmethod
  def _extractVodId(href):
    match = re.search(r"/v/([^/?#]+)\.html", str(href))
    return match.group(1) if match else ""

  @staticmethod
  def _parsePage(pg):
    digits = re.sub(r"\D", "", str(pg or ""))
    return max(1, int(digits)) if digits else 1

  @staticmethod
  def _parseTotal(html):
    match = re.search(r'class="ewave-total"[^>]*>([\d,]+)<', html)
    if not match:
      return 0
    return int(match.group(1).replace(",", ""))
