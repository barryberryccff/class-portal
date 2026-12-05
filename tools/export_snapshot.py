# -*- coding: utf-8 -*-
"""把云端「脱敏后的公共数据」导成 data.json，供静态托管（GitHub Pages / 自有域名）使用。

- 读的是 members_public 视图：手机号/生日/学号在数据库里已经打码，脚本拿不到明文
- **不要导 account_hash**：快照会公开在 GitHub Pages，学号只有 10 位且打码已暴露前后缀，
  对着 hash 枚举一万次就能还原全部学号。静态版的登录只认姓名，不需要任何 hash。
- 荣誉只导 approved：未审核和被退回的记录不进公开快照
- 月报（reports）属于内部材料，不导出

用法：python tools/export_snapshot.py
"""
import json
import os
import sys
import urllib.request
import datetime

ENDPOINT = "https://class-portal-18413.app.workbuddy.host"
KEY = "wbpk_q3LGNLbB9BhPCaQotqycSE_io2F3W1ZJSZEImkFH4XcTnQMUvy4CKs0"
HEADERS = {
    "Origin": ENDPOINT,
    "X-Wb-Webapp-Access-Key": KEY,
    "User-Agent": "Mozilla/5.0",
}

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "data.json")


def get(table, select, order=None):
    url = "%s/.cloud/database/rest/%s?select=%s" % (ENDPOINT, table, select)
    if order:
        url += "&order=" + order
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    data = {
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "members": get(
            "members_public",
            "id,name,sex,sid,dorm,room,account,role,duty,ethnicity,birth,phone,grp",
            "id",
        ),
        "honors": get(
            "honors",
            "id,kind,title,level,date_text,member_id,contest,note,status,by_name,photo_has,created_at",
            "created_at.desc",
        ),
        "contests": get("contests", "*", "created_at"),
        "events": get("events", "*", "created_at.desc"),
        "money": get("money", "*", "created_at.desc"),
        "resources": get("resources", "*", "created_at.desc"),
        "signups": get("signups", "*", "created_at.desc"),
    }
    # 公开快照只放已通过的荣誉
    data["honors"] = [h for h in data["honors"] if h.get("status") == "approved"]

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)

    # 官方静态托管不放行 .json（403），同时产一份 data.js：
    # 用 <script> 加载不受 MIME / 跨域限制，静态托管和本地双击都能用
    js_path = os.path.join(os.path.dirname(HERE), "data.js")
    with open(js_path, "w", encoding="utf-8") as f:
        f.write("/* 自动生成，请勿手改。重新生成：python tools/export_snapshot.py */\n")
        f.write("window.__SNAPSHOT = ")
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write(";\n")

    counts = {k: (len(v) if isinstance(v, list) else v) for k, v in data.items() if k != "generated_at"}
    print("写入", OUT)
    print("条数", counts)
    print("大小 %.1f KB" % (os.path.getsize(OUT) / 1024.0))


if __name__ == "__main__":
    sys.exit(main())
