#!/usr/bin/env python3
"""
content-hub: 카카오톡 "대화 내보내기" 파일을 읽어, 담당자와 나눈 대화에서 일정·가격·수량·요청·정산 신호를 뽑는다.

카카오톡은 대화를 읽는 공식 연결이 없다. 그래서 로빈님이 내보낸 txt/csv 파일만 읽는다(PC·안드로이드·아이폰·맥 형식 지원).
이 도구는 걸러 주기만 한다. 무엇을 운영센터에 넣을지는 클로드가 읽고 판단한다(.claude/skills/kakao-intake/SKILL.md).

  python content-hub/kakao_intake.py 내보낸파일.txt                         # 요약 + 신호 줄
  python content-hub/kakao_intake.py 내보낸파일.txt --since "2026-12-01 09:00"   # 그 뒤 대화만
  python content-hub/kakao_intake.py 내보낸파일.txt --all                   # 걸러내지 않고 전부(짧은 대화방)
  python content-hub/kakao_intake.py 내보낸파일.txt --json content-hub/data/kakao/방.json

전화번호·계좌번호·주민번호 모양의 숫자는 기본으로 가린다(--no-mask 로 끔). 결과는 공개 저장소에 커밋하지 않는다.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from datetime import datetime
from pathlib import Path

RX_PC_DAY = re.compile(r"^-{5,}\s*(\d{4})년 (\d{1,2})월 (\d{1,2})일")
RX_PC_MSG = re.compile(r"^\[(.+?)\] \[(오전|오후) (\d{1,2}):(\d{2})\] ?(.*)$")
RX_AND = re.compile(r"^(\d{4})년 (\d{1,2})월 (\d{1,2})일 (오전|오후) (\d{1,2}):(\d{2}), (.+?) : ?(.*)$")
RX_IOS = re.compile(r"^(\d{4})\. (\d{1,2})\. (\d{1,2})\. (오전|오후) (\d{1,2}):(\d{2}), (.+?) : ?(.*)$")
RX_SYS = re.compile(r"님이 (들어왔|나갔)습니다\.?$|님을 초대했습니다\.?$|^저장한 날짜|님과 카카오톡 대화$")

SIGNALS = [  # (이름, 정규식)
    ("일정", re.compile(r"\d{1,2}\s?[/.]\s?\d{1,2}(?!\d)|\d{1,2}월\s?\d{1,2}일|오픈|마감|라이브|촬영|발송|출고|입고|도착|일정|[월화수목금토일]요일|내일|모레|다음\s?주|이번\s?주")),
    ("가격·수량", re.compile(r"[\d,]+\s?(?:만\s?)?원|공구가|판매가|정가|할인|쿠폰|수량|재고|세트|구성|개입|[\d,]+\s?(?:개|박스|세트|ml|g|kg|L|리터)\b")),
    ("정산", re.compile(r"정산|입금|세금계산서|계산서|송금|지급")),
    ("요청·질문", re.compile(r"\?\s*$|주세요|부탁|가능할까요|가능한가요|확인|회신|알려|보내|공유|전달")),
    ("단점·문제", re.compile(r"단점|주의|불가|안\s?[돼됩]|품절|지연|하자|불량|교환|반품|취소|환불|파손|누락")),
    ("링크·자료", re.compile(r"https?://|상세페이지|시안|샘플|사진|파일|첨부")),
]
RX_PHONE = re.compile(r"(01[016789])[-.\s]?(\d{3,4})[-.\s]?(\d{4})")
RX_RRN = re.compile(r"\b(\d{6})[-\s]?([1-4]\d{6})\b")
RX_ACCOUNT = re.compile(r"\b\d{2,6}(?:-\d{2,6}){2,3}\b|\b\d{11,14}\b")


def to24(ampm: str, h: int) -> int:
    return (0 if h == 12 else h) + (12 if ampm == "오후" else 0)


def mask(text: str) -> str:
    text = RX_RRN.sub(lambda m: m.group(1) + "-*******", text)
    text = RX_PHONE.sub(lambda m: f"{m.group(1)}-****-{m.group(3)}", text)
    return RX_ACCOUNT.sub(lambda m: m.group(0)[:3] + "*" * max(len(m.group(0)) - 5, 3) + m.group(0)[-2:], text)


def parse_csv(text: str) -> list[dict]:
    """맥 카카오톡: Date,User,Message"""
    out = []
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 3 or row[0].strip().lower() == "date":
            continue
        try:
            ts = datetime.strptime(row[0].strip()[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        out.append({"ts": ts.strftime("%Y-%m-%d %H:%M"), "who": row[1], "x": row[2]})
    return out


def parse(text: str) -> tuple[str, list[dict]]:
    lines = text.splitlines()
    title = next((ln.strip() for ln in lines[:3] if ln.strip()), "")
    if lines and lines[0].lstrip("﻿").lower().startswith("date,"):
        return title, parse_csv(text)
    msgs, cur, day = [], None, None
    for raw in lines:
        line = raw.rstrip("\r")
        m = RX_PC_DAY.match(line)
        if m:
            day, cur = (int(m.group(1)), int(m.group(2)), int(m.group(3))), None
            continue
        m = RX_PC_MSG.match(line)
        if m and day:
            ts = datetime(*day, to24(m.group(2), int(m.group(3))), int(m.group(4)))
            cur = {"ts": ts.strftime("%Y-%m-%d %H:%M"), "who": m.group(1), "x": m.group(5)}
            msgs.append(cur)
            continue
        m = RX_AND.match(line) or RX_IOS.match(line)
        if m:
            ts = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), to24(m.group(4), int(m.group(5))), int(m.group(6)))
            cur = {"ts": ts.strftime("%Y-%m-%d %H:%M"), "who": m.group(7), "x": m.group(8)}
            msgs.append(cur)
            continue
        if cur is not None and line.strip() and not RX_SYS.search(line) and not re.match(r"^\d{4}년 \d{1,2}월 \d{1,2}일", line):
            cur["x"] += "\n" + line  # 여러 줄 메시지
    return title, msgs


def tags(text: str) -> list[str]:
    return [name for name, rx in SIGNALS if rx.search(text)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--since", help='"YYYY-MM-DD HH:MM" 이후 대화만 (지난번 처리한 마지막 시각)')
    ap.add_argument("--all", action="store_true", help="신호가 없는 줄도 전부 출력")
    ap.add_argument("--context", type=int, default=1, help="신호 줄 앞뒤로 같이 보여 줄 메시지 수 (기본 1)")
    ap.add_argument("--json", help="걸러낸 메시지를 JSON 으로 저장할 경로 (content-hub/data/ 아래 권장)")
    ap.add_argument("--no-mask", action="store_true", help="전화·계좌번호를 가리지 않음")
    a = ap.parse_args()
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = Path(a.file)
    if not p.exists():
        raise SystemExit(f"파일이 없습니다: {p}")
    raw = p.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace") if not raw.startswith(b"\xff\xfe") else raw.decode("utf-16")
    title, msgs = parse(text)
    if not msgs:
        raise SystemExit("대화를 읽지 못했습니다. 카카오톡 '대화 내보내기'로 만든 txt(또는 맥의 csv) 파일인지 확인하세요.")
    total = len(msgs)
    if a.since:
        msgs = [m for m in msgs if m["ts"] > a.since[:16]]
    if not a.no_mask:
        for m in msgs:
            m["x"] = mask(m["x"])
    for m in msgs:
        m["tags"] = tags(m["x"])
    keep = set()
    for i, m in enumerate(msgs):
        if a.all or m["tags"]:
            keep.update(range(max(0, i - a.context), min(len(msgs), i + a.context + 1)))
    shown = [msgs[i] for i in sorted(keep)]
    room = hashlib.sha1(title.encode("utf-8")).hexdigest()[:10]
    people = sorted({m["who"] for m in msgs})
    print(f"# 카카오톡 대화 읽기 결과")
    print(f"- 방: {title}")
    print(f"- 방 열쇠(처리 기록용): kakao-{room}")
    print(f"- 전체 {total:,}개 중 {'%s 이후 ' % a.since if a.since else ''}{len(msgs):,}개 · 참가자 {len(people)}명")
    if msgs:
        print(f"- 기간: {msgs[0]['ts']} ~ {msgs[-1]['ts']}  ← 마지막 시각을 다음 --since 에 쓴다")
        count = {name: sum(1 for m in msgs if name in m["tags"]) for name, _ in SIGNALS}
        print("- 신호: " + " · ".join(f"{k} {v}" for k, v in count.items()))
    print(f"\n## 대화 ({len(shown):,}개{'' if a.all else ', 신호가 있는 줄과 앞뒤'})\n")
    prev = None
    for i in sorted(keep):
        m = msgs[i]
        if prev is not None and i != prev + 1:
            print("  …")
        mark = "[" + ",".join(m["tags"]) + "] " if m["tags"] else ""
        body = m["x"].replace("\n", "\n      ")
        print(f"{m['ts']} {m['who']}: {mark}{body}")
        prev = i
    if a.json:
        out = Path(a.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"room": title, "key": f"kakao-{room}", "messages": shown}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
