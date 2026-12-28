"""Operation-specific quality findings, based only on explicit result fields."""

# Only these fixed descriptions can leave the assessor. No report file is opened.
_SIGNALS = {
    "reply_blocked": ("fail", "答复声明任务受阻。", "核实限制，补齐缺少的条件后再验收。"),
    "reply_partial": ("warn", "答复声明仅完成部分任务。", "对照要求列出未完成项，补交后逐项复核。"),
    "reply_no_evidence": ("fail", "答复声明已完成，却没有提供证据。", "补充能复查的结果与验证记录。"),
    "reply_no_limits": ("fail", "答复报告未完成，但未列出限制。", "说明具体障碍及尚待验证的部分。"),
    "prompt_sensitive": ("fail", "待检查内容含疑似敏感信息。", "在本地核对并移除敏感内容，再重新检查。"),
    "prompt_invalid": ("fail", "提示词或答复未通过内容检查。", "按检查项修正结构和内容，重新校验。"),
    "manual_review": ("warn", "人工评分中有项目未完全满足。", "按量表核对缺证或部分满足的项目。"),
    "generic_profile": ("info", "提示词使用了通用模型配置。", "核对目标模型的工具能力和格式约束。"),
    "context_truncated": (
        "warn",
        "部分参考资料超出提示词预算。",
        "精简资料或拆分任务，复查关键内容是否保留。",
    ),
    "test_failures": ("fail", "测试报告中有失败用例。", "回看对应断言和预期结果，修复后复测。"),
    "test_errors": ("fail", "测试报告中有运行错误。", "先核对用例环境和依赖，再重跑受影响的用例。"),
    "test_runner": ("fail", "测试进程或套件报告失败。", "核对本地运行记录，确认启动、构建和用例发现情况。"),
    "test_report_failed": ("fail", "测试报告未通过。", "核对失败项和执行环境，复测后再验收。"),
    "test_review": ("warn", "测试报告存在待复核项。", "检查报告完整性和实际执行的用例。"),
    "test_incomplete": (
        "warn",
        "测试报告中的用例状态或统计不完整。",
        "重新导出完整报告，核对用例总数和结束状态。",
    ),
    "no_tests": ("warn", "报告中没有实际执行的可见用例。", "核对测试发现范围和跳过条件。"),
    "tests_skipped": ("warn", "部分测试用例已跳过。", "确认跳过原因，补跑应覆盖的用例。"),
    "snapshot_assertion": ("fail", "离线界面回放的断言未通过。", "核对快照顺序、控件定位和预期状态。"),
    "interface_review": ("warn", "界面快照检查有待复核项。", "按报告核对控件标注和交互尺寸。"),
    "package_failed": ("fail", "应用包或清单未通过检查。", "按报告核对构建产物和预期发布条件。"),
    "package_review": ("warn", "应用包或清单仍有待复核项。", "逐项确认检查范围和目标平台要求。"),
    "signing_unverified": ("info", "本次包内容检查未核验平台签名。", "在目标平台补充签名与安装验证。"),
    "apk_signature": ("fail", "应用包签名验证未通过。", "核对原始签名产物和本机验证工具。"),
    "package_blocks": ("fail", "应用包分块校验未通过。", "核对文件、分块清单和原始构建产物。"),
    "visual_regression": ("fail", "画面差异超过设定阈值。", "核对基准图、界面状态和差异区域。"),
    "web_check": ("fail", "网页自动检查报告错误。", "按报告定位失败页面或步骤，修正后再测。"),
    "web_review": ("warn", "网页检查有待复核项。", "逐项确认警告所指的页面内容和可访问性。"),
    "lint_findings": ("warn", "代码静态检查发现问题。", "按报告的规则和位置核对源文件，修正后复查。"),
    "imports_partial": (
        "warn",
        "部分源码无法解析，导入图不完整。",
        "检查语法和解释器版本，修正后重建导入图。",
    ),
    "imports_unresolved": ("warn", "部分本地导入未能解析。", "核对包结构、相对导入和分析目录。"),
    "import_cycles": ("info", "静态导入图存在循环依赖。", "确认循环是否影响初始化，再决定是否拆分模块。"),
    "search_failed": ("fail", "全部检索来源均返回错误。", "核对来源状态，选择可用来源后重新检索。"),
    "search_partial": (
        "warn",
        "检索来源报告错误或结果不完整。",
        "核对缺失来源，补检后再判断证据是否充分。",
    ),
    "search_empty": ("info", "本次检索没有匹配项。", "核对检索范围，尝试同义词或调整筛选条件。"),
    "search_timeout": ("warn", "有检索来源响应超时。", "稍后重试或选择其他可用来源。"),
    "search_redirect": (
        "warn",
        "有检索来源要求跳转，请求已停止。",
        "确认该来源可直接访问或改用其他公开来源。",
    ),
    "search_rate_limit": ("warn", "有检索来源限制了请求频率。", "等待额度恢复，避免连续重试。"),
    "search_query": ("warn", "有检索来源未接受查询。", "按来源要求简化检索词和筛选条件。"),
    "search_access": ("warn", "有检索来源拒绝请求或要求验证。", "核对访问条件或改用其他公开来源。"),
    "search_response": ("warn", "有检索响应无法解析。", "检查来源格式和解析器是否匹配。"),
    "search_dependency": ("warn", "缺少所选来源需要的解析器。", "核对本机依赖或改用已支持的来源。"),
    "search_oversize": ("warn", "有检索响应超出大小限制。", "缩小检索范围，分批获取结果。"),
    "search_tls": ("warn", "有检索来源未通过证书验证。", "核对来源和证书状态，保留证书验证。"),
    "search_unavailable": ("warn", "有检索来源暂不可用。", "核对服务和连接状态，稍后重试。"),
    "graph_invalid": ("fail", "工作流图未通过结构校验。", "按首个问题核对节点、连线和输入类型。"),
    "data_invalid": ("fail", "输入数据未通过规则校验。", "核对错误位置和字段约束，修正后重新校验。"),
    "validation_truncated": ("info", "校验报告只列出了部分错误。", "先修正已列问题，再复查剩余错误。"),
    "checksum_mismatch": ("fail", "文件摘要与预期不一致。", "核对可信来源的摘要、算法和文件版本。"),
    "sarif_incomplete": (
        "fail",
        "扫描报告不完整，无法通过检查。",
        "核对运行状态和内联结果，重新导出完整报告。",
    ),
    "sarif_triggered": ("fail", "扫描报告有发现达到设定阈值。", "按报告位置复核触发项，再重新检查。"),
    "sarif_failed": ("fail", "扫描报告未通过检查。", "核对扫描运行状态和检查阈值。"),
    "policy_failed": ("fail", "策略报告未满足通过条件。", "核对失败项、警告阈值和有效检查数量。"),
    "policy_no_checks": ("fail", "策略报告中未发现有效检查。", "核对策略选择和实际执行范围，补做检查。"),
    "policy_warning": ("warn", "策略报告中存在警告。", "核对各项警告和项目验收要求。"),
    "policy_skipped": ("warn", "策略报告中有跳过的检查。", "核对跳过范围，补做必要检查。"),
    "inventory_skipped": ("warn", "依赖清单中有未纳入统计的条目。", "核对原始依赖清单和固定版本信息。"),
    "license_review": ("warn", "部分依赖的许可声明缺失或待复核。", "核对原始许可声明与项目允许范围。"),
    "log_malformed": ("warn", "部分日志记录无法按预期格式解析。", "核对原始行的格式，补全后重新统计。"),
    "log_review": ("info", "日志分析标记了需关注的记录。", "回看对应行和上下文，确认是否存在实际错误。"),
    "level_unreachable": ("fail", "关卡中有目标不可达。", "检查起点、信标和出口之间的通路。"),
    "level_over_budget": ("fail", "最短通关路线超过步数上限。", "调整路线或步数预算，再验证关卡。"),
    "level_unsolvable": ("fail", "关卡在当前条件下无法通关。", "检查目标是否可达以及最短路线的步数。"),
    "replay_lost": ("fail", "关卡回放已用尽步数且未通关。", "对照最短路线复核行动顺序和信标收集情况。"),
    "audio_target": ("fail", "输出音频未达到交付目标。", "核对成品复测的响度、真峰值和响度范围。"),
    "loudness_unmeasured": ("info", "未取得有效的综合响度测量值。", "检查片段时长、音轨选择和静音情况。"),
    "audio_loudness": ("fail", "成品综合响度超出目标容差。", "核对响度目标和增益，重新测量成品。"),
    "audio_peak": ("fail", "成品真峰值超过上限。", "预留峰值余量，重新编码后复测。"),
    "audio_range": ("fail", "响度范围未通过检查。", "确认响度范围可测且符合要求，必要时调整动态。"),
    "dub_sped_up": ("info", "部分配音为适配字幕时段而加速。", "试听加速片段，必要时精简台词或延长时段。"),
    "voices_empty": ("warn", "未列出可用的本地桌面语音。", "检查目标语言的语音可用性。"),
    "subtitle_check": ("fail", "字幕质检未通过。", "按问题编号核对字幕内容、时码和阅读阈值。"),
    "subtitle_timing": ("fail", "字幕时序或时长不符合检查要求。", "核对起止时间、排序、间隔和成片长度。"),
    "subtitle_readability": (
        "fail",
        "字幕内容或阅读负担未通过检查。",
        "检查空字幕、行长、行数和阅读速度。",
    ),
    "subtitle_trimmed": (
        "info",
        "部分字幕在时间调整后被截短或移除。",
        "核对成片边界和字幕偏移，确认保留了所需对白。",
    ),
    "midi_unpaired": ("warn", "乐谱中有未配对的音符事件。", "修正音符开启和结束事件后再合成。"),
    "frames_dropped": ("warn", "部分源帧未分配到输出帧。", "复查短帧和动作节奏，必要时提高输出帧率。"),
    "scenes_truncated": (
        "warn",
        "场景切分列表达到返回上限。",
        "分段复查或调整检测条件，核对未列出的切点。",
    ),
    "ocr_empty": ("warn", "未识别出文字。", "检查原图是否含字，核对语言、方向和裁剪范围。"),
    "ocr_review": (
        "warn",
        "文字识别的平均置信分低于七十分。",
        "对照原图复核关键文字，必要时调整版面和对比度。",
    ),
    "barcode_empty": ("info", "未检测到可读取的条码。", "核对码制、清晰度和留白区域。"),
    "sheet_truncated": ("warn", "工作表提取结果不完整。", "核对提取行数上限，分批读取剩余数据。"),
    "pdf_no_text": ("warn", "所选页面中有页面未提取到文字。", "核对空白页和图片页，必要时补做文字识别。"),
    "word_empty": ("info", "未提取到正文段落或表格。", "核对原文档中的图片、浮动对象和正文范围。"),
    "html_empty": ("info", "网页中未提取到正文字符。", "检查静态正文是否存在，必要时补充可读文本。"),
    "template_missing": ("warn", "模板中仍有占位符缺少对应值。", "补齐缺失字段后重新填充并检查文档。"),
    "template_unused": ("info", "部分填充值未被模板使用。", "核对字段名称和模板版本。"),
    "report_missing": ("info", "汇总数值列存在缺失值。", "复核统计口径及缺失值对汇总的影响。"),
    "join_empty": ("warn", "表格连接未匹配到任何左表记录。", "核对连接键和数据类型，检查空白和前导零。"),
    "font_missing": ("warn", "字体未覆盖部分待用字符。", "核对缺字清单和目标应用的字体回退效果。"),
    "css_partial": ("warn", "样式表解析遇到错误，色板可能不完整。", "修正样式表语法后重新检查颜色。"),
    "dxf_partial": ("warn", "图纸中有图元未计入几何统计。", "核对跳过的图元，避免将局部尺寸当作整体。"),
    "mesh_invalid": ("warn", "网格未通过闭合与定向检查。", "核对开边、绕向和退化面，修正后复查。"),
    "path_partial": ("warn", "路径语法检查提前停止。", "核对首个诊断，避免把已解析部分当作完整路径。"),
    "path_outside": ("warn", "折线路径中有点超出参考范围。", "核对参考范围、坐标和单位。"),
    "contrast_below_target": (
        "warn",
        "部分配色组合未达到指定对比度。",
        "调整相关前景色或背景色后重新检查。",
    ),
    "icon_enlarged": ("info", "部分图标由较小位图放大得到。", "核对大尺寸细节，必要时使用更高清的源图。"),
    "recolor_unmatched": ("warn", "部分指定颜色未匹配到可改色对象。", "核对原始颜色和可处理的样式范围。"),
    "diagram_unreachable": ("warn", "图中有节点无法从入口到达。", "复核入口选择和连线方向。"),
    "diagram_dead_end": ("warn", "图中有节点无法到达任何目标。", "复核目标设置和各分支的结束路径。"),
    "diagram_overlap": (
        "warn",
        "布局检查发现节点、标签或连线可能相互遮挡。",
        "调整方向、精简标签或拆分流程，再复核成图。",
    ),
    "diagram_crossings": ("info", "布局中存在交叉连线。", "复核分支可读性，必要时调整布局方向。"),
    "match_tie": ("warn", "文本匹配存在首位并列的候选。", "结合原始记录人工消歧，避免直接合并。"),
    "match_missing": ("info", "有文本查询未匹配到候选。", "核对候选范围、匹配方式和阈值。"),
}


def signal_info(code: str) -> dict:
    """Resolve a persisted code without exposing arbitrary stored data."""
    if type(code) is not str or code not in _SIGNALS:
        return {}
    severity, reason, advice = _SIGNALS[code]
    return {"code": code, "severity": severity, "reason": reason, "advice": advice}


def assess(op: str, result: dict) -> list[dict]:
    """Return up to six findings for a successfully returned pack result."""
    if type(op) is not str or not isinstance(result, dict):
        return []
    unique = dict.fromkeys(_codes(op, result))
    order = {"fail": 0, "warn": 1, "info": 2}
    ranked = sorted(unique, key=lambda code: order[_SIGNALS[code][0]])
    return [signal_info(code) for code in ranked[:6]]


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _items(value):
    return value if isinstance(value, list) else []


def _positive(value):
    return type(value) is int and value > 0


def _zero(value):
    return type(value) is int and value == 0


# Field names are scoped to the pack contract. In particular, a zero count,
# a false execution flag or a generic "error" field need not be an error.
_FLAGS = {
    "comfy.validate": ("valid", False, "graph_invalid"),
    "data.validate": ("valid", False, "data_invalid"),
    "defense.checksum": ("matched", False, "checksum_mismatch"),
    "quality.ruff_check": ("clean", False, "lint_findings"),
    "excel.extract": ("truncated", True, "sheet_truncated"),
    "video.scenes": ("truncated", True, "scenes_truncated"),
    "design.icon_set": ("upscaled", True, "icon_enlarged"),
    "cad.dxf_inspect": ("geometry_complete", False, "dxf_partial"),
    "cad.stl_inspect": ("closed_oriented", False, "mesh_invalid"),
    "cam.gcode_lint": ("complete", False, "path_partial"),
}

_COUNTS = {
    "defense.policy": ("skipped", "policy_skipped"),
    "defense.logs": ("malformed", "log_malformed"),
    "speech.dub": ("adjusted", "dub_sped_up"),
    "animation.breakdown": ("dropped", "frames_dropped"),
    "animation.to_video": ("dropped", "frames_dropped"),
    "music.inspect": ("unpaired", "midi_unpaired"),
    "table.report": ("missing", "report_missing"),
    "css.palette": ("parse_errors", "css_partial"),
}

_LISTS = {
    "cam.path_report": ("outside_indices", "path_outside"),
    "design.recolor": ("unmatched", "recolor_unmatched"),
    "pdf.extract": ("pages_without_text", "pdf_no_text"),
    "font.coverage": ("missing", "font_missing"),
}

_SEARCH_ERRORS = {
    "redirect": "search_redirect",
    "timeout": "search_timeout",
    "rate_limited": "search_rate_limit",
    "invalid_query": "search_query",
    "denied": "search_access",
    "challenge": "search_access",
    "invalid_response": "search_response",
    "unrecognized_layout": "search_response",
    "dependency": "search_dependency",
    "oversize": "search_oversize",
    "tls": "search_tls",
    "unavailable": "search_unavailable",
    "http": "search_unavailable",
}


def _tests(result):
    counts = _mapping(result.get("counts"))
    findings = {
        row["code"]
        for row in _items(result.get("findings"))
        if isinstance(row, dict) and type(row.get("code")) is str
    }
    failed = _positive(counts.get("failed"))
    errors = _positive(counts.get("errors"))
    exit_code = result.get("exit_code")
    runner = "runner_failed" in findings or (type(exit_code) is int and exit_code != 0)
    if failed:
        yield "test_failures"
    if errors:
        yield "test_errors"
    if runner:
        yield "test_runner"
    if result.get("verdict") == "fail" and not (failed or errors or runner):
        yield "test_report_failed"

    total, skipped = counts.get("total"), counts.get("skipped")
    empty = (
        "no_tests" in findings
        or _zero(total)
        or (_positive(total) and _positive(skipped) and total == skipped)
    )
    if "incomplete" in findings:
        yield "test_incomplete"
    if empty:
        yield "no_tests"
    elif _positive(skipped):
        yield "tests_skipped"
    elif result.get("verdict") == "review" and "incomplete" not in findings:
        yield "test_review"


def _prompt(result):
    if result.get("ok") is False:
        issues = _items(result.get("issues"))
        known = {
            "possible_secret": "prompt_sensitive",
            "missing_evidence": "reply_no_evidence",
            "missing_limits": "reply_no_limits",
        }
        specific = [code for key, code in known.items() if key in issues]
        if specific:
            yield from specific
        else:
            yield "prompt_invalid"
    status = result.get("declared_status")
    if status == "blocked":
        yield "reply_blocked"
    elif status == "partial":
        yield "reply_partial"
    ratings = _items(_mapping(result.get("review")).get("ratings"))
    if len(ratings) == 3 and all(type(n) is int and 0 <= n <= 2 for n in ratings) and min(ratings) < 2:
        yield "manual_review"


def _search(result):
    status = result.get("status")
    if status == "error":
        yield "search_failed"
    elif status == "partial":
        yield "search_partial"
        if _zero(result.get("count")):
            yield "search_empty"
    elif status == "empty":
        yield "search_empty"
    if status in ("error", "partial"):
        for source in _items(result.get("sources")):
            source = _mapping(source)
            code = source.get("code")
            if source.get("status") == "error" and type(code) is str and code in _SEARCH_ERRORS:
                yield _SEARCH_ERRORS[code]


def _codes(op, result):
    if op in _FLAGS:
        field, expected, code = _FLAGS[op]
        if result.get(field) is expected:
            yield code
    if op in _COUNTS:
        field, code = _COUNTS[op]
        if _positive(result.get(field)):
            yield code
    if op in _LISTS:
        field, code = _LISTS[op]
        if _items(result.get(field)):
            yield code

    if op == "prompt.check":
        yield from _prompt(result)
    elif op in ("prompt.compose", "prompt.compare"):
        if _mapping(result.get("context")).get("truncated") is True:
            yield "context_truncated"
        variants = [result] if op == "prompt.compose" else _items(result.get("variants"))
        if any(_mapping(row).get("fallback") is True for row in variants):
            yield "generic_profile"
    elif op in ("search.web", "search.scholar", "search.news", "search.github", "search.local"):
        yield from _search(result)
    elif op in ("appqa.test_report", "appqa.flutter_test"):
        yield from _tests(result)
    elif op.startswith(("appqa.", "webqa.", "nativeqa.", "quality.")):
        yield from _project(op, result)
    elif op.startswith("defense."):
        yield from _defense(op, result)
    elif op.startswith(("game.", "sound.", "speech.", "post.")):
        yield from _media(op, result)
    else:
        yield from _documents(op, result)


def _project(op, result):
    verdict = result.get("verdict")
    if op in ("appqa.apk", "appqa.android_manifest", "appqa.ipa", "appqa.msix"):
        if op == "appqa.apk" and result.get("signature_verified") is False:
            yield "apk_signature"
        elif op == "appqa.msix" and result.get("block_map_valid") is False:
            yield "package_blocks"
        elif verdict == "fail":
            yield "package_failed"
        elif verdict == "review":
            signing = {"appqa.ipa": "ios_signing", "appqa.msix": "windows_signing"}
            findings = _items(result.get("findings"))
            if op in signing and len(findings) == 1 and _mapping(findings[0]).get("code") == signing[op]:
                yield "signing_unverified"
            else:
                yield "package_review"
    elif op == "appqa.visual_diff" and verdict == "fail":
        yield "visual_regression"
    elif op == "nativeqa.audit" and verdict == "review":
        yield "interface_review"
    elif op == "nativeqa.replay" and verdict == "fail":
        yield "snapshot_assertion"
    elif op in ("webqa.static", "webqa.browser"):
        if result.get("passed") is False or (
            op == "webqa.browser" and _positive(result.get("errors"))
        ):
            yield "web_check"
        if _positive(result.get("warnings")):
            yield "web_review"
    elif op == "quality.python_imports":
        if _items(result.get("errors")):
            yield "imports_partial"
        if _positive(result.get("unresolved_count")):
            yield "imports_unresolved"
        if _items(result.get("cycles")):
            yield "import_cycles"


def _defense(op, result):
    if op in ("defense.sbom", "defense.sbom_diff", "defense.licenses"):
        baseline_skipped = op == "defense.sbom_diff" and _positive(result.get("baseline_skipped"))
        if _positive(result.get("skipped")) or baseline_skipped:
            yield "inventory_skipped"
        if op == "defense.licenses" and (
            _positive(result.get("unknown")) or _positive(result.get("review"))
        ):
            yield "license_review"
    elif op == "defense.sarif":
        if result.get("incomplete") is True:
            yield "sarif_incomplete"
        if _positive(result.get("triggered")):
            yield "sarif_triggered"
        elif result.get("passed") is False and result.get("incomplete") is not True:
            yield "sarif_failed"
    elif op == "defense.policy":
        if result.get("passed") is False:
            empty = all(_zero(result.get(key)) for key in ("successes", "warnings", "failures"))
            yield "policy_no_checks" if empty else "policy_failed"
        elif _positive(result.get("warnings")):
            yield "policy_warning"
    elif op == "defense.logs" and _positive(result.get("attention")):
        yield "log_review"


def _media(op, result):
    if op in ("game.level_check", "game.godot_level"):
        if result.get("solvable") is False:
            steps, budget = result.get("shortest_steps"), result.get("budget")
            if type(steps) is int and steps == -1:
                yield "level_unreachable"
            elif type(steps) is int and type(budget) is int and steps > budget:
                yield "level_over_budget"
            else:
                yield "level_unsolvable"
        elif op == "game.level_check" and _mapping(result.get("simulation")).get("state") == "lost":
            yield "replay_lost"
    elif op in ("sound.normalize", "sound.dialogue"):
        checks = _mapping(result.get("checks"))
        fields = {"loudness": "audio_loudness", "peak": "audio_peak", "lra": "audio_range"}
        failed = [code for field, code in fields.items() if checks.get(field) is False]
        if failed:
            yield from failed
        elif result.get("within_target") is False:
            yield "audio_target"
    elif op == "speech.voices" and _zero(result.get("count")):
        yield "voices_empty"
    elif op == "sound.analyze" and "integrated_lufs" in result and result["integrated_lufs"] is None:
        yield "loudness_unmeasured"
    elif op == "post.subtitle_qc" and result.get("passed") is False:
        counts = _mapping(result.get("counts"))
        timing = ("gap", "overlap", "out_of_order", "past_end", "invalid_time", "short", "long")
        reading = ("empty", "speed", "line_length", "line_count")
        timing_issue = any(_positive(counts.get(key)) for key in timing)
        reading_issue = any(_positive(counts.get(key)) for key in reading)
        if timing_issue:
            yield "subtitle_timing"
        if reading_issue:
            yield "subtitle_readability"
        if not (timing_issue or reading_issue):
            yield "subtitle_check"
    elif op == "post.subtitle_retime" and (
        _positive(result.get("dropped")) or _positive(result.get("clipped"))
    ):
        yield "subtitle_trimmed"


def _documents(op, result):
    if op == "data.validate" and result.get("truncated") is True:
        yield "validation_truncated"
    elif op in ("ocr.image", "ocr.searchable_pdf"):
        count, confidence = result.get("word_count"), result.get("confidence")
        if _zero(count):
            yield "ocr_empty"
        elif _positive(count) and type(confidence) in (float, int) and 0 <= confidence < 70:
            yield "ocr_review"
    elif op == "barcode.decode" and _zero(result.get("count")):
        yield "barcode_empty"
    elif op == "office.fill":
        if _items(result.get("missing")):
            yield "template_missing"
        if _items(result.get("unused")):
            yield "template_unused"
    elif op == "word.extract" and _zero(result.get("paragraphs")) and _zero(result.get("tables")):
        yield "word_empty"
    elif op == "html.text" and _zero(result.get("characters")):
        yield "html_empty"
    elif op == "table.join" and _zero(result.get("matched_left")) and _positive(result.get("left_only")):
        yield "join_empty"
    elif op == "design.contrast":
        passed = result.get("passes")
        if type(passed) is int and 0 <= passed < len(_items(result.get("pairs"))):
            yield "contrast_below_target"
    elif op in ("diagram.analyze", "diagram.flowchart", "diagram.mindmap"):
        analysis = result if op == "diagram.analyze" else _mapping(result.get("analysis"))
        if _items(analysis.get("unreachable")):
            yield "diagram_unreachable"
        if _items(analysis.get("cannot_finish")):
            yield "diagram_dead_end"
        if op != "diagram.analyze":
            quality = _mapping(result.get("quality"))
            overlaps = ("node_overlaps", "label_overlaps", "route_node_hits", "label_route_hits")
            if any(_positive(quality.get(field)) for field in overlaps):
                yield "diagram_overlap"
            if _positive(quality.get("crossings")):
                yield "diagram_crossings"
    elif op == "text.match":
        rows, matched = _items(result.get("results")), result.get("matched")
        if any(_mapping(row).get("tied") is True for row in rows):
            yield "match_tie"
        if type(matched) is int and 0 <= matched < len(rows):
            yield "match_missing"
