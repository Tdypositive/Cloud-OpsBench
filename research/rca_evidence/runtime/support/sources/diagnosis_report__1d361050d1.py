"""Expose a provisional diagnosis without altering the official answer."""

from method_v27 import parse_proposal


def diagnosis_report(record, answer):
    case = record.get("final_case") or {}
    observations = case.get("observations") or {}
    candidates = {item["id"]: item for item in case.get("candidates", [])}
    key = None
    if case:
        for event in reversed(record.get("controller_events", [])):
            fields = event.get("model_fields")
            if (event.get("model_action") == "PilotProposal" and isinstance(fields, dict)
                    and parse_proposal(fields, case)):
                key = fields["ranked_ids"][0]
                break
    candidate = candidates.get(key)
    accepted = answer["top_3_predictions"][0] if answer else None
    selected = candidate
    if accepted:
        selected = next((item for item in candidates.values()
                         if (item["object"], item["mechanism"]) ==
                         (accepted["fault_object"], accepted["root_cause"])), candidate)
    association = observations.get("E3") or {}
    association_verified = bool(selected and selected["association"])
    report = {
        "status": "已确认" if accepted else ("待确认" if candidate else "暂无可核验候选"),
        "confirmed": accepted,
        "candidate": {"fault_object": candidate["object"], "root_cause": candidate["mechanism"],
                      "description": candidate["description"]} if candidate else None,
        "verified_local_mechanisms": [
            {"fault_object": item["object"], "root_cause": item["mechanism"],
             "refs": [ref for ref in item["local_refs"] if ref in observations]}
            for item in candidates.values() if item["local"]
        ],
        "incident_association": {
            "status": "已核验" if association_verified else "未核验",
            "ref": "E3" if association_verified else None,
            "source_kind": (association.get("report_kind") or association.get("destination_kind")
                            or "failed_request") if association_verified else None,
        },
        "facts": [],
        "missing_evidence": [],
    }
    if accepted:
        report["facts"].append({"detail": answer["key_evidence_summary"]})
        return report
    if not candidate:
        report["missing_evidence"].append("需要能定位受影响对象并提出故障候选的记录。")
        return report

    e1 = observations.get("E1") or {}
    e4 = observations.get("E4") or {}
    quota = e1.get("verified_quota_arithmetic")
    dns = (e4.get("observed_pod") or {}).get("dns_pull_hosts")
    if quota:
        report["facts"].append({"detail": f"配额 {quota['quota']} 已用 {quota['used']}，增加请求 "
                                         f"{quota['request']} 会超过上限 {quota['hard']}。", "ref": "E1"})
    if e1.get("matching_account_rejection"):
        report["facts"].append({"detail": "已记录同一控制器的账号缺失拒绝。", "ref": "E1"})
    if dns:
        report["facts"].append({"detail": f"Pod 拉取镜像时，解析仓库域名 {'、'.join(dns)} 失败。", "ref": "E4"})
    if candidate["local"] and not report["facts"]:
        report["facts"].append({"detail": "候选对应的局部机制已通过核验。",
                                "refs": [ref for ref in candidate["local_refs"] if ref in observations]})
    if not candidate["local"]:
        report["missing_evidence"].append("需要能核验候选机制本身的记录。")
    if not candidate["association"]:
        report["missing_evidence"].append("需要带服务名和时间的实际失败请求、外部检查或报障记录，把异常和本次事故对上。")
    if candidate["competition"]:
        report["missing_evidence"].append("需要本次创建请求的编号和该次拒绝原因，区分同一控制器的竞争解释。")
    if not report["missing_evidence"]:
        report["missing_evidence"].append("尚未形成可提交的核验结果，请查看运行轨迹。")
    return report
