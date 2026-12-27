#!/usr/bin/env python3
"""按「错误类型 × 日期」汇总应用日志中的报错与空运行事件，输出一张 CSV 表。

用法：
    python log_error_summary.py
    python log_error_summary.py --root ./logs --out summary.csv

只读扫描，不修改、不删除任何日志文件；也不读取授权类文件内容。
"""

import argparse
import collections
import csv
import glob
import os
import re

DEFAULT_ROOT = os.getcwd()
DEFAULT_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "log_error_summary.csv")

# 匹配顺序即优先级：具体错误在前，通用结果/状态在后；每行只归入一类。
# 格式：(大类, 类型名, 命中关键词列表)
RULES = [
    ("网络", "DNS解析失败(11001)", ["getaddrinfo failed", "[Errno 11001]"]),
    ("网络", "连接被重置(10054)", ["ConnectionResetError", "[WinError 10054]"]),
    ("网络", "炉石离线/重连弹窗", ["detected offline/reconnect dialog"]),
    ("网络", "炉石自恢复(弹窗消失)", ["离线/重连弹窗已消失"]),
    ("网络", "对手无法连接错误页", ["由于你的对手无法连接"]),
    ("网络", "推荐服务409 seal过期", ["seal_expired"]),
    ("授权", "授权会话失效(401)", ["SESSION_INVALID", "EnsureLicenseAsync failed"]),
    ("授权", "开机自启授权未通过", ["授权未通过，本次没有启动"]),
    ("本地客户端", "炉石进程退出/恢复", ["exited before or after navigation", "炉石进程已恢复"]),
    ("本地客户端", "看门狗主循环卡死", ["[看门狗] 主循环", "未推进"]),
    ("本地客户端", "本地数据缺失(ERR_CARDGROUP)", ["ERR_CARDGROUP", "本地数据不完整"]),
    ("本地客户端", "内存链路stale/未就绪", ["ui-status.json stale", "Memory ui-status unavailable", "内存链路未就绪", "内存导出（实时）"]),
    ("游戏/服务端", "匹配超时取消排队", ["匹配超时，已取消排队"]),
    ("游戏/服务端", "服务端预测错误(player_id)", ["标准AI打法预测失败"]),
    ("游戏/服务端", "战网重连检查失败", ["Battle.net reconnect check failed"]),
    ("版本完整性", "核心闸门拒绝(CORE_GATE)", ["CORE_GATE_DENIED"]),
    ("推荐会话", "推荐服务原因未知", ["原因未知", "独立推荐客户端在对局中不健康", "独立推荐仍不健康"]),
    ("推荐会话", "闸门阻塞(空运行)", ["[闸门] 主循环已被"]),
    ("推荐会话", "推荐会话恢复健康", ["独立推荐客户端会话恢复健康"]),
]

# 日志里固定的说明文字含"凭据失效、证书校验失败、本地数据缺失"等词，
# 会把所有推荐报错都误伤，匹配前先剥离。
EXPLAIN_RE = re.compile(r"；确定失效才回退盒子模式（[^）]*）。?")
DATE_RE = re.compile(r"(\d{4})(\d{2})(\d{2})")


def classify(line):
    """返回 (大类, 类型名)；未命中任何规则返回 None。"""
    text = EXPLAIN_RE.sub("", line)
    for group, name, keywords in RULES:
        if any(k in text for k in keywords):
            return group, name
    return None


def collect_log_files(root):
    """找到 root 下所有 Runtime\\Logs 目录里的 .log 文件。"""
    pattern = os.path.join(root, "**", "Runtime", "Logs", "*.log")
    return sorted(glob.glob(pattern, recursive=True))


def summarize(paths):
    counts = collections.defaultdict(collections.Counter)  # (大类,类型) -> {MM-DD: n}
    group_of = {}
    days = set()
    file_count = 0
    for path in paths:
        base = os.path.basename(path)
        m = DATE_RE.search(base)
        day = f"{m.group(2)}/{m.group(3)}" if m else "未知日期"
        days.add(day)
        file_count += 1
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                hit = classify(line)
                if hit:
                    group, name = hit
                    counts[(group, name)][day] += 1
                    group_of[(group, name)] = group
    day_list = sorted(d for d in days if d != "未知日期")
    if "未知日期" in days:
        day_list.append("未知日期")
    return counts, day_list, file_count


def write_csv(out_path, counts, day_list):
    rows = []
    for (group, name), byday in counts.items():
        total = sum(byday.values())
        rows.append((total, group, name, byday))
    rows.sort(key=lambda r: (-r[0], r[1], r[2]))

    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["大类", "类型", *day_list, "合计"])
        for total, group, name, byday in rows:
            w.writerow([group, name, *[byday.get(d, 0) for d in day_list], total])
        # 各大类小计
        w.writerow([])
        group_day = collections.defaultdict(collections.Counter)
        for (group, name), byday in counts.items():
            for d, n in byday.items():
                group_day[group][d] += n
        for group in sorted(group_day, key=lambda g: -sum(group_day[g].values())):
            bd = group_day[group]
            w.writerow([group, "小计", *[bd.get(d, 0) for d in day_list], sum(bd.values())])
        w.writerow(["全部", "总计", *[sum(c.get(d, 0) for c in counts.values()) for d in day_list],
                    sum(sum(c.values()) for c in counts.values())])
    return rows


def main():
    ap = argparse.ArgumentParser(description="按类型 x 日期汇总日志报错与空运行事件")
    ap.add_argument("--root", default=DEFAULT_ROOT, help="日志根目录，默认当前目录")
    ap.add_argument("--out", default=DEFAULT_OUT, help="输出 CSV 路径")
    args = ap.parse_args()

    paths = collect_log_files(args.root)
    if not paths:
        print(f"未找到日志文件：{args.root}")
        return
    counts, day_list, file_count = summarize(paths)
    rows = write_csv(args.out, counts, day_list)

    print(f"扫描 {file_count} 个日志文件，日期 {day_list[0]} ~ {day_list[-1]}")
    print(f"按类型汇总（共 {len(rows)} 类）：")
    print(f"{'大类':<10} {'类型':<28} {'合计':>6}")
    print("-" * 48)
    for total, group, name, _ in rows:
        print(f"{group:<10} {name:<28} {total:>6}")
    print("-" * 48)
    print(f"CSV 已写出：{args.out}")


if __name__ == "__main__":
    main()
