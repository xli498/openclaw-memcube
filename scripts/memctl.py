#!/usr/bin/env python3
"""
memctl.py — MemCube 记忆管理工具
MemOS MemCube 理念的 OpenClaw 轻量实现

命令:
  check "内容"      查重
  search "关键词"    全文搜索记忆
  list              列出所有记忆（带元数据摘要）
  evolve-dry-run    检查 L1→L2 演化候选
  evolve            分析 L1 中可演化的候选话题
  stats             统计概览
  audit             只读元数据与时效复核
  review FILE       只读复核外部任务的记忆候选

设计原则:
- 零外部依赖（纯 Python 标准库）
- 容错解析（新旧格式兼容）
- 不修改文件（add 由 agent 手动写入）
"""

import argparse
import json
import re
import sys
import os
from collections import Counter
from datetime import date, datetime

WORKSPACE = os.environ.get("OPENCLAW_WORKSPACE", os.path.expanduser("~/.openclaw/workspace"))
MEMORY_MD = os.path.join(WORKSPACE, "MEMORY.md")
MEMORY_DIR = os.path.join(WORKSPACE, "memory")


def _daily_note_files():
    """返回 memory/ 下合法日期的 daily notes（YYYY-MM-DD.md），按日期倒序。

    仅匹配文件名形状不够：`9999-99-99.md` 也能通过正则，必须再用
    strptime 验证真实日历日期。
    """
    files = []
    try:
        names = os.listdir(MEMORY_DIR)
    except OSError:
        return []
    for f in names:
        if not re.match(r'^\d{4}-\d{2}-\d{2}\.md$', f):
            continue
        try:
            datetime.strptime(f[:-3], "%Y-%m-%d")
        except ValueError:
            continue
        files.append(f)
    return sorted(files, reverse=True)


def parse_memory_entries(*, strict=False) -> list[dict]:
    """解析 MEMORY.md 中的所有记忆条目。
    兼容两种格式：
      ### [标签1,标签2] 标题  <!-- @key value @key2 value2 -->  (新)
      ## 标题  (旧，无元数据)
    """
    if not strict and not os.path.exists(MEMORY_MD):
        return []

    try:
        with open(MEMORY_MD, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        if strict:
            raise
        print("⚠️ MEMORY.md 非 UTF-8 编码，无法解析（已跳过）", file=sys.stderr)
        return []
    except OSError as exc:
        if strict:
            raise
        print(f"⚠️ 无法读取 MEMORY.md: {exc}（已跳过）", file=sys.stderr)
        return []

    # 一级标题仅作为分区边界。围栏代码保留在正文里，示例标题不建条目。
    headings = list(_memory_headings(content))
    entries = []
    for index, (line, match) in enumerate(headings):
        heading_level = len(match.group(1))
        if heading_level == 1:
            continue
        tags_str = match.group(2) or ""
        title = match.group(3).strip()
        metadata_str = match.group(4) or ""

        # 提取标签
        tags = [t.strip() for t in tags_str.split(",") if t.strip()]

        # 解析元数据
        metadata = _parse_metadata(metadata_str)
        # Heading depth is formatting. Only explicit metadata can designate L3.
        level = metadata.get("level", "L2")
        if level not in ("L1", "L2", "L3"):
            level = "unknown"

        # 获取该条目后的内容
        end = headings[index + 1][1].start() if index + 1 < len(headings) else len(content)
        body = content[match.end():end]

        entries.append({
            "heading_level": heading_level,
            "level": level,
            "title": title,
            "tags": tags,
            "metadata": metadata,
            "body": body.strip(),
            "line": line,
            "start_pos": match.start(),
            "end_pos": end,
        })

    return entries


def _parse_metadata(meta_str: str) -> dict:
    """解析 @key value 格式的元数据"""
    matches = list(re.finditer(r"(?:^|\s)@([A-Za-z][\w-]*)(?:\s+|$)", meta_str))
    meta = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(meta_str)
        meta[match.group(1)] = meta_str[match.end():end].strip()
    return meta


def _memory_headings(content: str):
    """逐行识别标题，避免跨行读取标签、元数据或代码示例。"""
    heading = re.compile(
        r'^(#{1,3})[ \t]+(?:\[([^\]\n]*)\][ \t]*)?'
        r'(.+?)(?:[ \t]*<!--[ \t]*(.*?)[ \t]*-->)?[ \t]*$',
        re.MULTILINE,
    )
    fence = None
    offset = 0
    for number, line in enumerate(content.splitlines(keepends=True), 1):
        if fence:
            if fence.fullmatch(line.rstrip("\n")):
                fence = None
        else:
            opener = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
            if opener and not (opener[1][0] == "`" and "`" in opener[2]):
                marker = opener[1]
                # 闭合围栏须同字符，且长度不短于开头。
                fence = re.compile(r" {0,3}" + marker + marker[0] + r"*[ \t]*")
            elif match := heading.match(content, offset):
                yield number, match
        offset += len(line)


def _ngram_similarity(a: str, b: str, n: int = 2) -> float:
    """基于字符 n-gram 的 Jaccard 相似度"""
    def ngrams(s: str) -> set:
        s = s.lower()
        return {s[i:i + n] for i in range(len(s) - n + 1)}

    a_set = ngrams(a)
    b_set = ngrams(b)
    if not a_set or not b_set:
        return 0.0
    return len(a_set & b_set) / len(a_set | b_set)


def _keyword_match(query: str, text: str) -> float:
    """关键词匹配：查询中的词在文本中出现的比例"""
    # 提取查询中的关键片段（连续中文字符或英文单词）
    keywords = re.findall(r'[\u4e00-\u9fff]+|[a-zA-Z]+', query.lower())
    if not keywords:
        return 0.0
    text_lower = text.lower()
    matched = sum(1 for kw in keywords if kw in text_lower)
    return matched / len(keywords)


def _simple_similarity(query: str, title: str, body: str) -> float:
    """综合标题、正文关键词和短摘录的相似度。"""
    if query.strip().casefold() == title.strip().casefold():
        return 1.0
    # 标题 n-gram 相似度（短文本，更精确）
    title_sim = _ngram_similarity(query, title, n=2)
    # 关键词在正文中的覆盖率
    kw_sim = _keyword_match(query, body)
    # 标题 + 正文前 200 字的综合匹配
    body_excerpt = body[:200]
    if body_excerpt:
        excerpt_sim = _ngram_similarity(query, body_excerpt, n=2)
    else:
        excerpt_sim = 0.0
    return title_sim * 0.5 + kw_sim * 0.25 + excerpt_sim * 0.25


# ─── 命令实现 ──────────────────────────────────────

def cmd_check(query: str):
    """查重：输入内容与已有记忆的相似度"""
    entries = parse_memory_entries()

    if not entries:
        print("📭 MEMORY.md 中暂无记忆条目")
        return

    results = []
    for entry in entries:
        score = _simple_similarity(query, entry['title'], entry['body'])
        if score > 0.08:
            results.append((score, entry))

    results.sort(key=lambda x: x[0], reverse=True)

    if not results:
        print("未发现相似记忆，仍需人工核验来源和时效。")
        return

    print(f"🔍 发现 {len(results)} 条可能相关的记忆:\n")
    for score, entry in results:
        if score > 0.7:
            icon = "🔴"
        elif score >= 0.4:
            icon = "🟡"
        else:
            icon = "🟢"
        confidence = entry["metadata"].get("confidence", "?")
        created = entry["metadata"].get("created", "?")
        status = entry["metadata"].get("status", "active")

        print(f"{icon} 相似度: {score:.2%} | @{confidence} | {created} | [{status}]")
        print(f"   标题: {entry['title']}")
        print(f"   标签: {', '.join(entry['tags']) if entry['tags'] else '(无)'}")
        body_preview = entry['body'][:120].replace('\n', ' ')
        print(f"   内容: {body_preview}{'...' if len(entry['body']) > 120 else ''}")
        print()

    high = [r for r in results if r[0] > 0.7]
    mid = [r for r in results if 0.4 <= r[0] <= 0.7]
    if high:
        print(f"⚠️  {len(high)} 条高度相似（>70%），建议合并或跳过")
    elif mid:
        print(f"💡 {len(mid)} 条中度相关（40-70%），可考虑加交叉引用")
    else:
        print("✅ 所有匹配项相似度较低，可以安全写入")


def cmd_search(keyword: str):
    """全文搜索"""
    entries = parse_memory_entries()
    if not entries:
        print("📭 MEMORY.md 中暂无记忆条目")
        return

    keyword_lower = keyword.lower()
    results = []
    for entry in entries:
        text = f"{entry['title']} {entry['body']} {' '.join(entry['tags'])}"
        count = text.lower().count(keyword_lower)
        if count > 0:
            results.append((count, entry))

    results.sort(key=lambda x: x[0], reverse=True)

    if not results:
        print(f"🔍 未找到匹配 '{keyword}' 的记忆")
        return

    print(f"🔍 找到 {len(results)} 条匹配 '{keyword}' 的记忆:\n")
    for count, entry in results:
        confidence = entry["metadata"].get("confidence", "?")
        created = entry["metadata"].get("created", "?")
        status = entry["metadata"].get("status", "active")
        level = entry["level"]

        print(f"  [{level}] {entry['title']} (匹配 {count} 次)")
        tag_str = ', '.join(entry['tags']) if entry['tags'] else '(无)'
        print(f"       @{confidence} | {created} | [{status}] | 标签: {tag_str}")
        body_preview = entry['body'][:150].replace('\n', ' ↵ ')
        print(f"       {body_preview}{'...' if len(entry['body']) > 150 else ''}")
        print()


def cmd_list():
    """列出所有记忆"""
    entries = parse_memory_entries()
    if not entries:
        print("📭 MEMORY.md 中暂无结构化记忆条目")
        print("   提示: 旧格式（无 <!-- @... --> 元数据）的 ## 条目也能识别")
        return

    active = [e for e in entries if e["metadata"].get("status", "active") == "active"]
    outdated = [e for e in entries if e["metadata"].get("status") == "outdated"]
    archived = [e for e in entries if e["metadata"].get("status") == "archived"]
    legacy = [e for e in entries if not e["metadata"]]

    print(f"🧠 MEMORY.md: {len(entries)} 条记忆")
    print(f"   🟢 活跃: {len(active)} | 🔴 过时: {len(outdated)} | 📦 归档: {len(archived)}")
    if legacy:
        print(f"   ⚡ 旧格式（无元数据）: {len(legacy)}")
    print(f"\n{'':4} {'确信度':10} {'创建日期':12} {'标题'}")
    print("-" * 65)

    for entry in entries:
        status = entry["metadata"].get("status", "active")
        confidence = entry["metadata"].get("confidence", "legacy" if not entry["metadata"] else "?")
        created = entry["metadata"].get("created", "?")
        status_icon = "🟢" if status == "active" else "🔴" if status == "outdated" else "⚡"
        print(f"{status_icon} [{entry['level']}] {confidence:10} {created:12} {entry['title'][:42]}")

    if outdated:
        print(f"\n⚠️  {len(outdated)} 条过时记忆待清理")


def cmd_evolve_dry_run():
    """检查 L1→L2 演化候选"""
    if not os.path.isdir(MEMORY_DIR):
        print("📭 memory/ 目录不存在")
        return

    files = _daily_note_files()

    if not files:
        print("📭 没有 daily notes")
        return

    recent = files[:7]
    print(f"📋 最近 {len(recent)} 天的 daily notes:\n")

    unevolved = 0
    for fname in recent:
        fpath = os.path.join(MEMORY_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            print(f"  ⚠️ {fname}: 非 UTF-8，已跳过")
            continue
        lines = content.strip().count('\n') + 1
        evolved = "[✓ 已演化]" in content
        icon = "✅" if evolved else "📝"
        status = "已演化" if evolved else "待演化"
        print(f"  {icon} {fname}: {lines} 行 [{status}]")
        if not evolved:
            unevolved += 1

    if os.path.exists(MEMORY_MD):
        mtime = datetime.fromtimestamp(os.path.getmtime(MEMORY_MD))
        hours = max(0, (datetime.now() - mtime).total_seconds() / 3600)
        print(f"\n📄 MEMORY.md 最后更新: {mtime.strftime('%Y-%m-%d %H:%M')} ({hours:.1f} 小时前)")
        if hours > 24:
            print("💡 超过 24 小时未更新，建议执行记忆演化")

    if unevolved > 0:
        print(f"\n⚠️  {unevolved} 天的 daily notes 尚未演化")
    else:
        print("\n✅ 所有 daily notes 已演化")


def cmd_evolve():
    """分析 L1 daily notes 中可演化的候选话题"""
    if not os.path.isdir(MEMORY_DIR):
        print("📭 memory/ 目录不存在")
        return

    files = _daily_note_files()[:7]

    all_keywords = Counter()
    file_contents = {}

    for fname in files:
        fpath = os.path.join(MEMORY_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            print(f"⚠️ 跳过非 UTF-8 daily note: {fname}")
            continue
        if "[✓ 已演化]" in content:
            continue
        file_contents[fname] = content

        # 提取中文关键短语
        phrases = re.findall(r'[\u4e00-\u9fff\w#@./-]{4,30}', content)
        for p in sorted(set(phrases)):
            if re.match(r'^[\d\-.:/#@_]{4,}$', p):
                continue
            all_keywords[p.strip()] += 1

    repeated = [(p, c) for p, c in all_keywords.items() if c >= 2]
    repeated.sort(key=lambda x: x[1], reverse=True)

    if not repeated:
        print("✅ 未发现明显的重复话题需要演化")
        return

    print(f"🔍 发现 {len(repeated)} 个跨天重复出现的话题:\n")
    for phrase, count in repeated[:20]:
        containing = [f for f, c in file_contents.items() if phrase in c]
        print(f"  📌 '{phrase}' 出现 {count} 次 ({len(containing)} 天):")
        for cf in containing[:3]:
            print(f"     - {cf}")
        print()

    print(f"💡 建议: 将这些重复话题提炼为 L2 记忆写入 MEMORY.md")


def level_counts(entries):
    counts = Counter(entry["level"] for entry in entries)
    return {k: counts[k] for k in ("L1", "L2", "L3", "unknown")}


def task_evidence(entries):
    """Group by topic and scope without printing memory text or identifiers."""
    groups = {}
    for entry in entries:
        meta = entry["metadata"]
        source = meta.get("source_task")
        if (meta.get("status", "active") != "active" or not source or not meta.get("scope")
                or meta.get("confidence") != "verified" or entry["level"] not in ("L1", "L2")):
            continue
        topic = " ".join(entry["title"].casefold().split())
        key = (meta["scope"], entry["level"], topic)
        groups.setdefault(key, {}).setdefault(source, entry["line"])
    return [{"level": level, "lines": list(sources.values()), "tasks": len(sources)}
            for (_, level, _), sources in groups.items()
            if len(sources) >= (2 if level == "L1" else 3)]


def cmd_stats():
    """统计概览"""
    entries = parse_memory_entries()

    active = [e for e in entries if e["metadata"].get("status", "active") == "active"]
    outdated = [e for e in entries if e["metadata"].get("status") == "outdated"]
    archived = [e for e in entries if e["metadata"].get("status") == "archived"]
    legacy = [e for e in entries if not e["metadata"]]
    verified = [e for e in entries if e["metadata"].get("confidence") == "verified"]

    all_tags = []
    for e in entries:
        all_tags.extend(e["tags"])

    tag_counts = Counter(all_tags)
    levels = level_counts(entries)

    print("🧠 MemCube 记忆统计")
    print("=" * 40)
    print(f"  总记忆条目:     {len(entries)}")
    print(f"  活跃:           {len(active)} 🟢")
    print(f"  过时:           {len(outdated)} 🔴")
    print(f"  归档:           {len(archived)} 📦")
    print(f"  旧格式(无元数据): {len(legacy)} ⚡")
    print(f"  已确认:         {len(verified)} ✅")
    for level, count in levels.items():
        print(f"  {level} 条目: {count}")

    if tag_counts:
        print(f"\n📊 标签分布 (Top 10):")
        for tag, count in tag_counts.most_common(10):
            print(f"  #{tag}: {count}")

    if os.path.exists(MEMORY_MD):
        size_kb = os.path.getsize(MEMORY_MD) / 1024
        print(f"\n📄 MEMORY.md: {size_kb:.1f} KB")

    if os.path.isdir(MEMORY_DIR):
        daily_files = _daily_note_files()
        total_kb = sum(os.path.getsize(os.path.join(MEMORY_DIR, f)) / 1024
                       for f in daily_files)
        print(f"📋 Daily Notes: {len(daily_files)} 天, {total_kb:.1f} KB")


# ─── main ─────────────────────────────────────────

CHECKS = {
    "empty": "正文为空",
    "duplicate_title": "活跃标题重复",
    "missing_source": "缺少来源",
    "invalid_level": "层级未识别",
    "duplicate_id": "记忆编号重复",
    "invalid_status": "状态未识别",
    "invalid_confidence": "置信度缺失或未识别",
    "missing_date": "缺少创建及更新日期",
    "invalid_date": "日期格式或日历日期无效",
    "future_date": "日期晚于检查日",
    "reversed_dates": "更新日期早于创建日期",
    "review_due": "已达到指定复核间隔",
}


def audit_entries(entries, as_of, days):
    """Return locations and fixed reason codes only, never memory content."""
    active = [entry for entry in entries
              if entry["metadata"].get("status") not in {"outdated", "archived"}]
    def topic(entry):
        return (entry["metadata"].get("scope"), " ".join(entry["title"].casefold().split()))

    titles = Counter(topic(e) for e in active)
    ids = Counter(e["metadata"].get("id") for e in active)
    findings = []
    for entry in active:
        meta = entry["metadata"]
        issues = []
        if not entry["body"]:
            issues.append("empty")
        if entry["level"] == "unknown":
            issues.append("invalid_level")
        if meta.get("id") and ids[meta["id"]] > 1:
            issues.append("duplicate_id")
        if titles[topic(entry)] > 1:
            issues.append("duplicate_title")
        if not meta.get("source"):
            issues.append("missing_source")
        if meta.get("status", "active") != "active":
            issues.append("invalid_status")
        if meta.get("confidence") not in {"verified", "inferred", "speculative"}:
            issues.append("invalid_confidence")

        dates = {}
        for key in ("created", "updated"):
            if key not in meta:
                continue
            raw = meta[key]
            try:
                value = date.fromisoformat(raw)
                if value.isoformat() != raw:
                    raise ValueError
            except ValueError:
                issues.append("invalid_date")
                break
            dates[key] = value
        if "invalid_date" not in issues:
            if not dates:
                issues.append("missing_date")
            elif max(dates.values()) > as_of:
                issues.append("future_date")
            elif len(dates) == 2 and dates["updated"] < dates["created"]:
                issues.append("reversed_dates")
            elif days and (as_of - max(dates.values())).days >= days:
                issues.append("review_due")
        if issues:
            findings.append({"line": entry["line"], "issues": issues})
    return {"levels": level_counts(entries), "as_of": as_of.isoformat(), "days": days, "checked": len(active),
            "excluded": len(entries) - len(active), "findings": findings}


def cmd_audit(args):
    parser = argparse.ArgumentParser(prog="memctl.py audit", description="只读检查 MEMORY.md")
    parser.add_argument("--days", type=int, help="满多少天提示复核，默认不按天数提醒")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today(), help="检查日 YYYY-MM-DD")
    parser.add_argument("--json", action="store_true", help="仅输出统计、行号和原因码")
    parser.add_argument("--strict", action="store_true", help="有待复核条目时返回 1")
    options = parser.parse_args(args)
    if options.days is not None and options.days < 1:
        parser.error("--days 必须为正整数")
    try:
        entries = parse_memory_entries(strict=True)
    except (OSError, UnicodeDecodeError):
        if options.json:
            print(json.dumps({"error": "memory_unreadable"}))
        else:
            print("无法读取 MEMORY.md，请检查工作区、权限和 UTF-8 编码。", file=sys.stderr)
        return 2
    report = audit_entries(entries, options.as_of, options.days)
    if options.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f"检查日 {report['as_of']} · 检查 {report['checked']} 条 · "
              f"跳过过时或归档 {report['excluded']} 条 · 待复核 {len(report['findings'])} 条")
        print("全部条目层级", report["levels"])
        for item in report["findings"]:
            reasons = "、".join(CHECKS[code] for code in item["issues"])
            print(f"MEMORY.md:{item['line']}  {reasons}")
    return int(options.strict and bool(report["findings"]))


def cmd_review(args):
    """Inspect a handoff without echoing any memory, task or candidate text."""
    parser = argparse.ArgumentParser(prog="memctl.py review")
    parser.add_argument("candidate")
    options = parser.parse_args(args)
    try:
        with open(options.candidate, "rb") as f:
            raw = f.read(16385)
        if len(raw) > 16384:
            raise ValueError
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or set(data) != {
            "source", "level", "status", "completed_at", "roles",
            "confidence", "expires_at", "summary",
        }:
            raise ValueError
        if (data["level"] != "L1" or data["status"] != "pending_review"
                or not re.fullmatch(r"task:[a-zA-Z0-9_-]{8,64}", data["source"])):
            raise ValueError
        roles = data["roles"]
        if (not isinstance(roles, list) or not 2 <= len(roles) <= 8
                or not all(re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", r) for r in roles)
                or len(set(roles)) != len(roles)):
            raise ValueError
        when = datetime.fromisoformat(data["completed_at"].replace("Z", "+00:00"))
        if when.tzinfo is None or not isinstance(data["summary"], str) or len(data["summary"]) > 1000:
            raise ValueError
        summary = data["summary"].strip()
        confidence = data["confidence"]
        if confidence not in (None, "verified", "inferred", "speculative") and (
            type(confidence) not in (int, float) or not 0 <= confidence <= 1
        ):
            raise ValueError
        expiry = data["expires_at"]
        if expiry is not None:
            expiry = date.fromisoformat(expiry)
        entries = parse_memory_entries(strict=True)
    except (ValueError, OSError, AttributeError, TypeError, RecursionError, OverflowError):
        print("候选格式无效或 MEMORY.md 无法读取，未进行复核。", file=sys.stderr)
        return 2

    issues = []
    if not summary:
        issues.append("missing_summary")
    if confidence is None:
        issues.append("missing_confidence")
    if expiry is None:
        issues.append("missing_expiry")
    elif expiry <= date.today() or expiry <= when.date():
        issues.append("expired")
    if when > datetime.now(when.tzinfo):
        issues.append("future_source")
    matches = [e["line"] for e in entries if summary and
               _simple_similarity(summary, e["title"], e["body"]) > 0.08]
    if matches:
        issues.append("possible_duplicate")
    print(json.dumps({"issues": issues, "similar_lines": matches, "requires_human_review": True}))
    return int(bool(issues))


def main():
    if len(sys.argv) < 2:
        print("用法: memctl.py <命令> [参数]")
        print("命令: check | search | list | evolve-dry-run | evolve | stats | audit | review")
        print("示例: python3 skills/memcube/scripts/memctl.py check '用户偏好 DeepSeek'")
        sys.exit(1)

    cmd = sys.argv[1]
    args = sys.argv[2:]

    if cmd == "evolve" and args == ["--tasks"]:
        try:
            entries = parse_memory_entries(strict=True)
        except (OSError, UnicodeDecodeError):
            print("无法读取 MEMORY.md", file=sys.stderr)
            sys.exit(2)
        print(json.dumps({"candidates": task_evidence(entries), "requires_human_review": True}))
        return
    if cmd == "review":
        sys.exit(cmd_review(args))
    if cmd == "audit":
        sys.exit(cmd_audit(args))

    commands = {
        "check": lambda: cmd_check(" ".join(args)),
        "search": lambda: cmd_search(" ".join(args)),
        "list": cmd_list,
        "evolve-dry-run": cmd_evolve_dry_run,
        "evolve": cmd_evolve,
        "stats": cmd_stats,
    }

    if cmd in commands:
        if cmd in ("check", "search"):
            # 空字符串参数（如 search ""）也会绕过 not args 校验，
            # 且 "".count 语义会让所有条目误报匹配，必须按内容判空
            if not " ".join(args).strip():
                print(f"❌ {cmd} 命令需要非空参数")
                sys.exit(1)
        commands[cmd]()
    else:
        print(f"❌ 未知命令: {cmd}")
        print("可用命令: check | search | list | evolve-dry-run | evolve | stats | audit | review")
        sys.exit(1)


if __name__ == "__main__":
    main()
