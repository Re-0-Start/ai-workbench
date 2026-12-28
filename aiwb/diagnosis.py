"""Local failure classification. Only fixed codes and reviewed hints may leave here."""

from __future__ import annotations

import errno
import re
from urllib.error import HTTPError, URLError

from .base import WorkError

_HINTS = {
    "interactive_required": (
        "此功能需要本机前台交互终端。",
        "使用本地前台入口。远程工具和重定向管道不会请求 Windows 提权。",
    ),
    "invalid_feedback": (
        "评价类型、分数或步骤号无效。",
        "用 recent 核对真实运行编号和步骤数量，再给出一到五分及对应类别。",
    ),
    "unknown_run": (
        "找不到对应运行记录。",
        "查看当前工作台的 recent 和 issues，使用该机器上的实际运行编号。",
    ),
    "invalid_run": ("运行编号格式错误。", "直接使用上次返回的 run_id。"),
    "operation_failed": (
        "操作失败，现有信息不足以确定原因。",
        "核对首个失败步骤及其输入，用最小脱敏样例单独复现。",
    ),
    "invalid_json": ("JSON 数据未通过校验。", "核对 UTF-8、JSON 语法、重复键、非有限数字及输入大小。"),
    "invalid_params": ("参数与操作声明不符。", "用 describe 核对必填项、字段名、类型及允许范围。"),
    "param_missing": ("缺少必填参数。", "按 describe 的 required 补齐必填项，包括嵌套对象内的字段。"),
    "param_unknown": ("含有未声明的参数。", "按 describe 的 inputs 核对拼写，移除多余字段。"),
    "param_type": (
        "参数类型不符合声明。",
        "按 describe 的 type 传入对应的 JSON 类型，区分数字、布尔值和字符串。",
    ),
    "param_range": ("数值超出允许范围。", "用 describe 核对单位、上下限及是否允许取边界值。"),
    "param_enum": ("参数不在可选值内。", "从 describe 的 enum 中选值，并保持大小写一致。"),
    "input_path": (
        "输入路径未通过工作目录检查。",
        "核对文件是否存在及类型是否正确，只选工作目录内允许访问的本地非敏感文件或目录。",
    ),
    "output_path": (
        "输出位置或文件名不符合要求。",
        "使用本地可写输出目录和普通文件名，避免链接或跨越工作区。",
    ),
    "workspace": ("所选工作目录无效。", "选择本机已存在的项目文件夹，避开磁盘根目录和网络共享。"),
    "invalid_config": ("本机工具路径配置无效。", "将工具路径配置为可信的本机绝对路径，再用 doctor 核实。"),
    "input_changed": ("处理期间输入或模块发生了变化。", "固定模块版本，使用同一份只读输入副本重新验证。"),
    "consent_required": (
        "当前工作目录缺少所需授权。",
        "先查看 permissions 并向用户说明所需范围，未明确授权时选用无需此权限的操作。",
    ),
    "missing_dependency": (
        "操作依赖尚未就绪。",
        "用 doctor 和 describe 核对缺项，恢复可信配套依赖或选用已就绪操作。",
    ),
    "missing_tool": (
        "未找到操作所需的外部工具。",
        "用 doctor 查看工具状态，核对本机工具配置及可执行文件是否存在。",
    ),
    "missing_resource": (
        "缺少所需的模块资源。",
        "用 doctor 查缺项，从已验证的同版本完整包恢复资源后复查。",
    ),
    "component_changed": (
        "依赖组件与已验证内容不一致。",
        "停止加载该组件，保留原件，用可信的同版本发布包重建副本。",
    ),
    "digest_mismatch": (
        "资源或组件未通过完整性校验。",
        "暂停使用该文件，从可信版本恢复副本，校验摘要一致后再试。",
    ),
    "pin_mismatch": ("依赖锁未通过校验。", "暂停安装和加载，从可信发布包恢复匹配的依赖锁后重新校验。"),
    "unsupported_os": (
        "当前系统与操作要求不符。",
        "用 doctor 核实系统支持情况，改用兼容操作或受支持的系统。",
    ),
    "permission_denied": (
        "系统拒绝访问所需资源。",
        "核对当前账户的读写权限，改用已获准访问的输入和可写的输出目录。",
    ),
    "file_locked": ("文件正被占用或锁定。", "保留原件，等待占用文件的程序完成操作后再试。"),
    "file_not_found": (
        "系统找不到所需的文件或目录。",
        "检查工作目录、输入文件及工具配置，确认上一步已产生所需文件。",
    ),
    "exists": ("目标已存在，无法按原计划创建。", "保留原件，选用未占用的新名称或新输出目录。"),
    "path_too_long": ("文件名或路径超过系统限制。", "缩短文件名和目录层级，在获准的较短本地路径下重试。"),
    "disk_full": (
        "可用存储空间不足。",
        "检查临时目录与输出目录所在磁盘的可用空间，换用空间充足的可写目录。",
    ),
    "memory_limit": ("内存分配失败。", "降低分辨率、批量大小或并发数，再用小样本验证。"),
    "os_error": (
        "系统操作失败，未确认具体原因。",
        "先在本机核对系统错误码、路径和可用资源，再单独复现失败步骤。",
    ),
    "encoding": ("文本编码或解码失败。", "确认原始编码，按操作要求指定编码或将副本转为 UTF-8。"),
    "tool_failed": (
        "外部工具返回失败状态。",
        "用 doctor 核对工具版本和依赖，再用最小输入检查该工具的首条报错。",
    ),
    "timeout": (
        "操作超过等待时限。",
        "先确认前次操作是否完成，再缩小处理范围或分批运行，必要时在允许范围内调整时限。",
    ),
    "dns_error": ("网络地址解析失败。", "核对网络连接和本机 DNS 设置，恢复后再试或改用本地来源。"),
    "network_error": (
        "网络连接未建立或已中断。",
        "核对网络与服务状态，确认请求是否已完成，再决定是否重试。",
    ),
    "source_unavailable": (
        "暂时无法从指定来源获取资源。",
        "检查来源可用性和网络状态，优先使用此前已验证的本地版本。",
    ),
    "tls": ("网络证书未通过验证。", "核对系统时间和受信任的证书配置，保留证书验证，确认来源可信后再试。"),
    "rate_limited": ("服务限制了请求频率或额度。", "遵守来源给出的等待时间，减少并发和重复请求。"),
    "denied": ("远端服务拒绝了访问。", "确认允许访问的范围，改用其他已授权的公开来源。"),
    "http": ("远端服务返回 HTTP 错误。", "核对请求格式和来源状态，确认临时故障后再重试。"),
    "invalid_query": ("查询不符合公开检索要求。", "只用不含凭据、账号或项目私密内容的公开关键词。"),
    "candidate_failed": ("评测候选未能生成。", "单独检查失败候选的输入与依赖，修复后按相同条件重新评测。"),
    "unknown_operation": (
        "操作未在当前工作台登记。",
        "用 find 查找已登记的操作，用 describe 确认名称与参数。",
    ),
    "invalid_flow": (
        "工作流结构或步骤引用不符合要求。",
        "检查步骤数量、唯一标识和引用顺序，只引用前面步骤声明的输出。",
    ),
    "missing_result": (
        "引用的可选结果并未生成。",
        "检查上一步的实际输出和生成条件，确认字段存在后再引用。",
    ),
    "invalid_result": (
        "模块返回的结果类型不符合要求。",
        "单独复现该步骤，检查模块是否返回符合声明的 JSON 对象。",
    ),
    "invalid_recipe": (
        "配方定义未通过校验。",
        "核对 inputs、steps 和输出引用，实际数据通过类型匹配的 $input 占位符传入。",
    ),
    "recipe_scope": (
        "配方包含需要额外授权的操作。",
        "仅选离线且无需执行受信任项目的操作，将受限步骤移出配方。",
    ),
    "recipe_failed": (
        "配方工作流未成功完成。",
        "核对运行回执中首个失败步骤，单独验证其输入和依赖后再试运行配方。",
    ),
    "recipe_check_failed": (
        "配方指定的结果检查未返回布尔真值。",
        "核对 checks 引用与实际输出，修复未达标的步骤后再用 recipe-try 验证。",
    ),
    "recipe_conflict": (
        "配方版本已发生变化。",
        "用 recipe-show 读取当前版本，核对差异后再基于最新版本提交。",
    ),
    "recipe_not_found": (
        "未找到指定配方或版本。",
        "用 recipes 查找名称，再用 recipe-history 核实可用版本。",
    ),
    "recipe_changed": (
        "配方内容与登记摘要不符。",
        "暂停执行，用 recipe-history 核对版本，检查先前已验证的配方副本。",
    ),
    "dub_duration": (
        "整轨配音时长未满足字幕覆盖或四小时上限要求。",
        "省略 duration_ms 自动对齐，或将其设为不小于最后一条 end_ms 且不超过四小时的毫秒数。",
    ),
    "dub_timing": (
        "配音字幕的时间顺序或区间无效。",
        "按 start_ms 排序，确保起点早于 end_ms，各条不重叠且在四小时内结束。",
    ),
    "dub_text": ("配音字幕文本无效。", "每条使用非空纯文本，移除控制字符，每条最多 2048 字符。"),
    "dub_speed": (
        "有台词在允许的加速范围内仍无法放入对应时段。",
        "精简该条台词或延长对应字幕时段，检查语速和 max_speedup 后试配。",
    ),
    "dub_adjustment": (
        "配音变速处理失败。",
        "用 doctor 检查 FFmpeg，再用单条字幕试配，核对原音与变速结果。",
    ),
    "dub_limit": (
        "配音字幕条数或总字数超出限制。",
        "按时间顺序分批，每批 1 至 100 条且合计最多 12000 字符。",
    ),
    "voice_missing": (
        "未匹配到可用的本地语音。",
        "用 speech.voices 查看已启用的桌面语音，核对 voice 与 language 是否匹配。",
    ),
    "no_speech": ("所选音频未识别出语音。", "试听所选片段，核对音轨序号、起止时间和识别语言。"),
    "media_range": (
        "所选时间区间不符合素材时长要求。",
        "先核对素材时长和时间单位，确保起点早于终点，终点不超过素材结尾。",
    ),
    "transition_duration": (
        "片段可用时长无法容纳转场。",
        "缩短转场或延长片段，为中间片段预留前后两次转场的时间。",
    ),
    "media_format": (
        "媒体文件头与扩展名不一致。",
        "检查实际格式与完整性，使用支持的编码和容器重新导出副本。",
    ),
    "video_track": ("未能读取视频轨道。", "确认素材包含可解码的视频流，核对容器格式、编码和文件完整性。"),
    "subtitle_encoding": (
        "字幕无法按所选编码读取。",
        "核对字幕原始编码，用 encoding 指定匹配的编码或将副本转为 UTF-8。",
    ),
    "subtitle_format": (
        "无法解析字幕结构或时间码。",
        "核对实际字幕格式、文件头、时间码和各字幕块之间的空行。",
    ),
    "audio_track": ("未能处理所选音轨。", "核对音轨序号、编码和素材完整性，用短片段验证解码是否正常。"),
    "source_extension": (
        "文件扩展名不在此工具的支持范围内。",
        "用 describe 核对工具支持的文件类型，选择与实际格式匹配的源文件。",
    ),
    "source_missing": (
        "所选目录中没有可分析的 Python 模块。",
        "核对 project 指向的源码目录，确认包含可读取的 Python 源文件。",
    ),
    "source_limit": (
        "源文件或检查范围超过工具限制。",
        "选择较小的源码目录，单个源文件控制在 256 KiB、10000 行以内。",
    ),
    "source_parse": ("工具未能解析源文件。", "检查文件扩展名和目标语法版本，优先修复首个语法错误后复查。"),
    "ruff_format": (
        "Ruff 无法完成格式化。",
        "先用 quality.ruff_check 定位语法问题，核对 Python 目标版本后再格式化。",
    ),
    "tool_start": (
        "外部工具未能启动。",
        "用 doctor 核对工具路径与运行环境，检查可执行文件权限及路径长度。",
    ),
}

# Runner wraps pack exceptions with their class name. Never emit this name.
_KINDS = {
    "PermissionError": "permission_denied",
    "FileNotFoundError": "file_not_found",
    "FileExistsError": "exists",
    "OSError": "os_error",
    "MemoryError": "memory_limit",
    "ModuleNotFoundError": "missing_dependency",
    "ImportError": "missing_dependency",
    "UnicodeError": "encoding",
    "UnicodeDecodeError": "encoding",
    "UnicodeEncodeError": "encoding",
    "JSONDecodeError": "invalid_json",
    "TimeoutError": "timeout",
    "TimeoutExpired": "timeout",
    "CalledProcessError": "tool_failed",
    "gaierror": "dns_error",
    "SSLCertVerificationError": "tls",
    "ConnectionError": "network_error",
    "ConnectionRefusedError": "network_error",
    "ConnectionResetError": "network_error",
    "ConnectionAbortedError": "network_error",
    "URLError": "network_error",
    "HTTPError": "http",
}

# Older packs signal validation errors with fixed message prefixes. Scope these to
# the originating pack so arbitrary strings from an unrelated operation cannot match.
_PACK_HINTS = {
    "quality": {
        "请提供有效的 UTF-8 源文件": "encoding",
        "文件扩展名不受支持": "source_extension",
        "单文件超过 256 KiB": "source_limit",
        "目录条目超过 8192": "source_limit",
        "模块数超过 256": "source_limit",
        "项目源码超过 4 MiB": "source_limit",
        "Ruff 无法格式化": "ruff_format",
        "Prettier 无法解析文件": "source_parse",
        "Python 语法有误": "source_parse",
        "未找到可分析的 Python 模块": "source_missing",
    },
    "speech": {
        "没有匹配的本地语音": "voice_missing",
        "未识别出语音": "no_speech",
        "无法读取音轨": "audio_track",
        "需要 Windows PowerShell 和 System.Speech": "missing_dependency",
        "缺少本地转写资源": "missing_resource",
        "本地转写资源 SHA-256 校验失败": "digest_mismatch",
        "本地转写资源大小校验失败": "digest_mismatch",
    },
    "video": {
        "起止时间须满足": "media_range",
        "取帧时间必须早于": "media_range",
        "FFmpeg 处理超时": "timeout",
        "FFmpeg 启动失败": "tool_start",
        "FFmpeg 未能读取视频轨道": "video_track",
        "素材文件头与扩展名不匹配": "media_format",
        "片段太短，请缩短转场": "transition_duration",
    },
    "sound": {
        "音频入点与出点需": "media_range",
        "音频处理超时": "timeout",
        "FFmpeg 无法处理该音轨": "audio_track",
        "文件头与扩展名不匹配": "media_format",
        "交叉淡化超过可用片段长度": "transition_duration",
    },
    "post": {
        "字幕编码不匹配": "subtitle_encoding",
        "字幕块 ": "subtitle_format",
        "WebVTT 缺少 WEBVTT 文件头": "subtitle_format",
        "ASS 对白时间码或字段不完整": "subtitle_format",
    },
    "webqa": {"浏览器测试超时": "timeout", "缺少 webqa 浏览器组件": "missing_dependency"},
}


def _pack_code(op: str, message: str) -> str | None:
    if op == "speech.dub":
        if message.startswith("配音时长必须覆盖最后一条字幕"):
            return "dub_duration"
        if message.startswith("定时配音需 1 至 100 条字幕"):
            return "dub_limit"
        if re.match(r"第 [0-9]+ 条配音调整语速失败", message):
            return "dub_adjustment"
        if re.match(r"第 [0-9]+ 条字幕时间无效", message):
            return "dub_timing"
        if re.match(r"第 [0-9]+ 条字幕需要有效的纯文本", message):
            return "dub_text"
        if re.match(r"第 [0-9]+ 条配音原长 [0-9]+ 毫秒，时段仅 [0-9]+ 毫秒，无法在限速内放入", message):
            return "dub_speed"
    for prefix, code in _PACK_HINTS.get(op.partition(".")[0], {}).items():
        if message.startswith(prefix):
            return code
    return None


def error_info(code: str) -> dict:
    """Resolve a stored code to a fresh, safe result, including for unknown versions."""
    if type(code) is not str or len(code) > 48 or code not in _HINTS:
        code = "operation_failed"
    reason, advice = _HINTS[code]
    return {"code": code, "severity": "fail", "reason": reason, "advice": advice}


def _work_code(error: WorkError) -> str:
    code = error.code
    if code == "comparison_timeout":
        return "timeout"
    if code == "candidate_failed":
        detail = error.context.get("detail")
        if isinstance(detail, dict) and type(inner := detail.get("code")) is str:
            if inner == "operation_failed" and type(kind := detail.get("kind")) is str:
                return _KINDS.get(kind, code)
            if inner in _HINTS and inner != "operation_failed":
                return inner
    if code == "missing_dependency":
        missing = error.context.get("missing")
        if isinstance(missing, (list, tuple)):
            kinds = {v.partition(":")[0] for v in missing if isinstance(v, str)}
            if "os" in kinds:
                return "unsupported_os"
            if kinds == {"tool"}:
                return "missing_tool"
            if kinds == {"resource"}:
                return "missing_resource"
    if code == "invalid_params":
        # Match the validator's own prefix, never arbitrary text in an unknown key.
        match = re.match(
            r"^params[.a-zA-Z0-9_\[\]]* (缺少 |未知参数 |数据类型应为 |数值越界|超过允许范围|请选择 )",
            error.args[0][:256] if error.args and type(error.args[0]) is str else "",
        )
        if match:
            return {
                "缺少 ": "param_missing",
                "未知参数 ": "param_unknown",
                "数据类型应为 ": "param_type",
                "数值越界": "param_range",
                "超过允许范围": "param_range",
                "请选择 ": "param_enum",
            }[match[1]]
    return code


def _classify(op: str, error: Exception, depth: int = 0) -> str:
    code = "operation_failed"
    kind = type(error).__name__
    cause = error.__cause__
    if isinstance(error, WorkError):
        code = _work_code(error)
        if code not in ("operation_failed", "candidate_failed", "recipe_failed", "source_unavailable"):
            return code
        kind = error.context.get("kind")
    elif isinstance(error, HTTPError):
        if error.code == 429:
            return "rate_limited"
        return "denied" if error.code in (401, 403, 451) else "http"
    elif isinstance(error, URLError):
        if isinstance(error.reason, Exception):
            cause = error.reason
    elif isinstance(error, OSError):
        win = getattr(error, "winerror", None)
        if win in (32, 33):
            return "file_locked"
        if win in (39, 112) or error.errno == errno.ENOSPC:
            return "disk_full"
        if win == 206 or error.errno == errno.ENAMETOOLONG:
            return "path_too_long"
    if isinstance(cause, Exception) and depth < 6:
        specific = _classify(op, cause, depth + 1)
        if specific != "operation_failed":
            return specific
    message = error.args[0][:256] if error.args and type(error.args[0]) is str else ""
    if (
        op.startswith("search.")
        and kind == "PermissionError"
        and message == "联网检索需要显式设置 network=true。"
    ):
        return "consent_required"
    if kind in ("ValueError", "RuntimeError", None) and (pack_code := _pack_code(op, message)):
        return pack_code
    return _KINDS.get(kind, code) if type(kind) is str else code


def diagnose(op: str, error: Exception, params: dict | None = None) -> dict:
    """Derive a replayable hint without retaining parameters or exception details."""
    return error_info(_classify(op if type(op) is str else "", error))
