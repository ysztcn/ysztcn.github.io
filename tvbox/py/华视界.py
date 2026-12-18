import json
import math
import re

import requests
import urllib3

from base.spider import Spider

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class Spider(Spider):
  HOST = "https://huashijie.tv"
  UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
  )
  PAGE_SIZE = 20
  SEARCH_PAGE_SIZE = 12

  CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "连续剧"},
    {"type_id": "3", "type_name": "综艺"},
    {"type_id": "4", "type_name": "动漫"},
    {"type_id": "37", "type_name": "短剧"},
    {"type_id": "38", "type_name": "纪录片"},
  ]

  SUB_TYPES = {
    "1": [
      ("动作片", "6"), ("喜剧片", "7"), ("爱情片", "8"), ("科幻片", "9"),
      ("恐怖片", "10"), ("犯罪片", "20"), ("战争片", "12"), ("动漫片", "21"),
      ("剧情片", "11"), ("纪录片", "22"),
    ],
    "2": [
      ("国产剧", "13"), ("欧美剧", "16"), ("日韩剧", "15"),
      ("港台剧", "14"), ("海外剧", "25"),
    ],
    "3": [
      ("大陆综艺", "26"), ("日韩综艺", "27"), ("港台综艺", "28"),
      ("欧美综艺", "29"), ("海外综艺", "30"),
    ],
    "4": [
      ("国产动漫", "31"), ("日本动漫", "32"), ("欧美动漫", "33"),
      ("海外动漫", "34"),
    ],
  }

  AREAS = [
    "大陆", "香港", "台湾", "美国", "韩国", "日本", "泰国", "新加坡",
    "马来西亚", "印度", "英国", "法国", "加拿大", "西班牙", "俄罗斯", "其它",
  ]

  YEARS = [str(year) for year in range(2026, 1999, -1)]

  SORTS = [("最近更新", "time_add"), ("人气高低", "hits_month"), ("评分高低", "score")]

  def getName(self):
    return "华视界"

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
    self._apiHeaders = dict(self._headers, Accept="application/json, text/plain, */*")

  def isVideoFormat(self, url):
    return bool(re.search(r"\.(m3u8|mp4|flv)(\?|$)", str(url), re.I))

  def manualVideoCheck(self):
    return False

  def destroy(self):
    pass

  def homeContent(self, filter):
    videos, _ = self._getList({"limit": str(self.PAGE_SIZE), "offset": "0"})
    return {
      "class": [dict(item) for item in self.CLASSES],
      "filters": self._buildFilters() if filter else {},
      "list": videos,
    }

  def homeVideoContent(self):
    videos, _ = self._getList({"limit": str(self.PAGE_SIZE), "offset": "0"})
    return {"list": videos}

  def categoryContent(self, tid, pg, filter, extend):
    page = self._parsePage(pg)
    params = extend or {}
    typeId = str(params.get("class") or tid)
    query = {
      "type_id": typeId,
      "limit": str(self.PAGE_SIZE),
      "offset": str((page - 1) * self.PAGE_SIZE),
    }
    if params.get("area"):
      query["vod_area"] = str(params["area"])
    if params.get("year"):
      query["vod_year"] = str(params["year"])
    if params.get("sort"):
      query["orderby"] = str(params["sort"])
    videos, total = self._getList(query)
    pageCount = max(1, math.ceil(total / self.PAGE_SIZE))
    return {
      "list": videos,
      "page": page,
      "pagecount": pageCount,
      "limit": self.PAGE_SIZE,
      "total": total,
    }

  def searchContent(self, key, quick, pg="1"):
    page = self._parsePage(pg)
    info = self._getJson(
      "/api.php/search/index",
      {
        "module": "all",
        "limit": str(self.SEARCH_PAGE_SIZE),
        "page": str(page),
        "wd": str(key or ""),
      },
    )
    vodInfo = info.get("vod") or {}
    rows = vodInfo.get("list") or []
    total = int(vodInfo.get("total") or len(rows))
    pageCount = max(1, math.ceil(total / self.SEARCH_PAGE_SIZE))
    return {
      "list": [self._mapVod(row) for row in rows],
      "page": page,
      "pagecount": pageCount,
      "limit": self.SEARCH_PAGE_SIZE,
      "total": total,
    }

  def detailContent(self, ids):
    vid = str(ids[0]).strip() if ids else ""
    if not vid:
      return {"list": []}
    info = self._getJson("/api.php/vod/get_detail", {"vod_id": vid})
    if not info:
      return {"list": []}
    playFrom, playUrl = self._buildPlayList(info)
    vod = self._mapVod(info)
    vod.update({
      "vod_id": str(info.get("vod_id") or vid),
      "vod_remarks": str(info.get("vod_remarks") or ""),
      "vod_score": str(info.get("vod_score") or ""),
      "vod_content": str(info.get("vod_content") or info.get("vod_blurb") or ""),
      "vod_play_from": "$$$".join(playFrom),
      "vod_play_url": "$$$".join(playUrl),
    })
    return {"list": [vod]}

  def playerContent(self, flag, id, vipFlags):
    playId = str(id or "")
    if self.isVideoFormat(playId):
      return {"parse": 0, "url": playId, "header": self._buildPlayHeaders()}
    playPage = playId if playId.startswith("http") else f"{self.host}/{playId.lstrip('/')}"
    rsp = self._session.get(playPage, headers=self._headers, timeout=20, verify=False)
    rsp.encoding = "utf-8"
    mediaUrl = self._extractMediaUrl(rsp.text)
    if mediaUrl:
      return {"parse": 0, "url": mediaUrl, "header": self._buildPlayHeaders()}
    return {"parse": 1, "playUrl": "", "url": playPage}

  def _getJson(self, path, params=None):
    url = f"{self.host}{path}"
    rsp = self._session.get(url, params=params, headers=self._headers, timeout=20, verify=False)
    rsp.encoding = "utf-8"
    data = rsp.json()
    if data.get("code") != 1:
      raise RuntimeError(f"华视界接口错误: {url} params={params} resp={data}")
    return data.get("info") or {}

  def _getList(self, params):
    info = self._getJson("/api.php/vod/get_list", params)
    rows = info.get("rows") or []
    total = int(info.get("total") or len(rows))
    return [self._mapVod(row) for row in rows], total

  def _mapVod(self, item):
    vodId = item.get("vod_id")
    if vodId is None:
      vodId = item.get("id", "")
    return {
      "vod_id": str(vodId),
      "vod_name": str(item.get("vod_name") or item.get("name") or ""),
      "vod_pic": str(item.get("vod_pic") or item.get("pic") or ""),
      "vod_remarks": str(item.get("vod_remarks") or item.get("remarks") or ""),
      "vod_year": str(item.get("vod_year") or item.get("year") or ""),
      "vod_area": str(item.get("vod_area") or item.get("area") or ""),
      "vod_actor": str(item.get("vod_actor") or item.get("actor") or ""),
      "vod_director": str(item.get("vod_director") or item.get("director") or ""),
      "type_name": str(item.get("vod_class") or item.get("class") or ""),
    }

  def _buildFilters(self):
    areaValues = [{"n": "全部", "v": ""}] + [{"n": area, "v": area} for area in self.AREAS]
    yearValues = [{"n": "全部", "v": ""}] + [{"n": year, "v": year} for year in self.YEARS]
    sortValues = [{"n": name, "v": value} for name, value in self.SORTS]
    filters = {}
    for category in self.CLASSES:
      tid = category["type_id"]
      groups = []
      subTypes = self.SUB_TYPES.get(tid) or []
      if subTypes:
        typeValues = [{"n": "全部", "v": ""}]
        typeValues += [{"n": name, "v": value} for name, value in subTypes]
        groups.append({"key": "class", "name": "类型", "value": typeValues})
      groups.append({"key": "area", "name": "地区", "value": areaValues})
      groups.append({"key": "year", "name": "年份", "value": yearValues})
      groups.append({"key": "sort", "name": "排序", "value": sortValues})
      filters[tid] = groups
    return filters

  def _buildPlayList(self, info):
    vid = str(info.get("vod_id") or "")
    playFrom, playUrl = [], []
    for lineIndex, line in enumerate(info.get("vod_play_list") or [], 1):
      urls = line.get("urls") or []
      if not urls:
        continue
      playerInfo = line.get("player_info") or {}
      lineName = str(line.get("note") or playerInfo.get("show") or line.get("from") or f"线路{lineIndex}")
      sid = line.get("sid") or lineIndex
      episodes = []
      for epIndex, ep in enumerate(urls, 1):
        epName = str(ep.get("name") or f"第{epIndex}集")
        playPath = f"/index.php/vod/play/id/{vid}/sid/{sid}/nid/{epIndex}.html"
        episodes.append(f"{epName}${playPath}")
      playFrom.append(lineName)
      playUrl.append("#".join(episodes))
    return playFrom, playUrl

  def _buildPlayHeaders(self):
    return {"User-Agent": self.UA, "Referer": self.host + "/"}

  @staticmethod
  def _extractMediaUrl(html):
    match = re.search(r"player_aaaa\s*=\s*(\{.*?\})\s*;?\s*</script>", html, re.S)
    if match:
      try:
        data = json.loads(match.group(1))
      except ValueError:
        data = {}
      url = str(data.get("url") or "").strip().replace("\\/", "/")
      if url:
        return url
    match = re.search(r'"contentUrl"\s*:\s*"([^"]+)"', html)
    if match:
      return match.group(1).replace("\\/", "/").strip()
    match = re.search(r'"url"\s*:\s*"(https?[^"]+?\.(?:m3u8|mp4)[^"]*)"', html, re.I)
    if match:
      return match.group(1).replace("\\/", "/").strip()
    return ""

  @staticmethod
  def _parsePage(pg):
    digits = re.sub(r"\D", "", str(pg or ""))
    return max(1, int(digits)) if digits else 1
