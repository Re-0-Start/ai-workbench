"""Pre-execution quality goals. No tools, file access or content inspection.

Each rule describes the deliverable, preparation and an independent check.
The final flag means that judging quality also requires human review.
"""

_DEFAULT = (
    "交付项与约定的格式和范围一致",
    "先明确用途、验收样例和不可丢失的内容",
    "逐项对照交付清单，用独立样例核对关键结果",
    True,
)

_RULES = {
    # Audio and speech
    "sound.analyze": ("响度、真峰值和静音区间可复核", "选对音轨，按底噪设静音阈值和最短时长", "独立复测响度，核对静音总长、截断和不可测项", False),
    "sound.cues": ("提示音起点与目标帧同步", "按项目实际帧率换算采样位置并留足尾音", "对照提示表逐处回放，核对首尾采样点", True),
    "sound.denoise": ("底噪减弱且语音细节清晰", "用静音段估计噪声底，保留原声作同响度对照", "交替试听原声和成品，检查齿音、尾音与水声", True),
    "sound.dialogue": ("对白清楚自然，响度达标", "从原轨校准底噪和低切，保留动态与峰值余量", "复测响度偏差不超过 0.5 LU，核对真峰值和响度范围，试听气声与重音", True),
    "sound.duck": ("人声清晰，音乐随停顿自然恢复", "按最轻对白设阈值，按句间停顿设恢复时间", "回听首字和停顿，核对音乐增益变化和混音峰值", True),
    "sound.equalize": ("频段均衡且峰值受控", "先定位问题频段，给叠加增益留余量", "同响度切换前后版本，比较频谱和峰值", True),
    "sound.extract": ("导出目标音轨并符合采样率和声道约定", "按轨道顺序确认语言，明确后续处理所需格式", "解码成品核对轨道内容、时长、采样率和声道", False),
    "sound.join": ("片段顺序正确，接缝自然", "对齐音量，按较短片段选择淡化长度", "核对总时长扣除重叠量，逐个试听接缝", True),
    "sound.mix": ("各轨按时间线同步，主次清晰", "对齐起点和声像，为多轨叠加留峰值余量", "回听最密集处，复测削波和各轨首尾位置", True),
    "sound.normalize": ("交付音频响度达标", "先测原轨动态，按最终编码预留真峰值余量", "解码成品复测响度偏差不超过 0.5 LU，核对真峰值及响度范围", False),
    "sound.retime": ("速度与音高按设定独立变化", "按源时长和速度核算目标时长，选定保留音高", "测量输出时长和基频，试听瞬态与尾音", True),
    "sound.trim": ("采样点边界准确，淡入淡出自然", "按源采样率换算入出点，避开切断发音", "比对采样数并回听首尾是否有爆音", True),
    "speech.voices": ("可用本地语音按名称和语言列明", "先列出所需语种和口音", "与本机已安装语音逐项核对，标明缺失语种", False),
    "speech.synthesize": ("配音清晰，逐行字幕与发音同步", "按语种选择音色，分行处理长句与数字", "逐行对照原稿试听，抽查字幕起止和末句", True),
    "speech.transcribe": ("对白转写准确，字幕与原声对齐", "选准音轨、原语种和片段边界，准备专名表", "对照原声听校首中尾、专名、数字和字幕时码", True),
    "speech.dub": ("对白落在指定时段内，留白自然", "按语速估算各句容量，先精简过长台词", "逐句比对字幕时码，重点试听加速段和尾音", True),
    "music.analyze": ("节奏、调性候选和卡点有依据", "按音乐风格约束速度区间，匹配剪辑帧率", "随原声核对重拍和调性，排查倍速或半速误判", True),
    "music.inspect": ("音符、轨道与速度拍号变化统计可重建", "先区分轨道和时间基准，保留完整速度图", "按速度图重算时长，核对起止音符和未配对事件", False),
    "music.render_midi": ("MIDI 转录音频保留节拍、音高变化和尾音", "核对速度图、移调和尾音长度，预留峰值", "对照音符表回听变速点，检查时长、尾音及峰值", True),
    "music.score": ("配乐段落、情绪和画面节点吻合", "明确主题、节拍与画面重音，预排段落长度", "随画面听校转折与收尾，复测时长和峰值", True),
    "music.sequence": ("各轨音符、力度与节拍符合编排", "统一节拍基准，检查重叠音和末音时值", "对照乐谱复算音符起止，分轨试听重音与休止", True),
    "music.sfx": ("音效落点准确，层次清楚", "按目标帧设瞬态，给叠加音效留峰值余量", "随画面回放每个触发点，复测混音峰值和尾音", True),
    "audacity.labels": ("标记位置、区间及可选频段可回读", "统一时间和频率单位，区分点标记与区间", "回读标签并逐项比对数量、起止和频段", False),
    "audacity.read_labels": ("标签轨的时间、文本及扩展频段可还原", "核对标签版本和时间单位，保留扩展行", "按源行复核标签数、时间顺序及频段归属", False),
    # Subtitles, editing and video
    "post.subtitle_read": ("按原序号列出选段对白与起止时码", "确认字幕编码及第一页序号", "对照原件抽查首尾条目，核对总数和后续分页", False),
    "post.subtitle_write": ("字幕时码有序，文字和断行清晰", "统一毫秒基准，按语义断行并预留阅读时间", "回读条数与起止时码，随片复查重叠、断行和字速", True),
    "post.subtitle_convert": ("转换保留对白、时码与指定修订", "选准源编码，确认目标格式支持所需样式", "回读核对条数、换行、译文和首尾时码误差", True),
    "post.subtitle_qc": ("按交付阈值定位时码、重叠与阅读问题", "以实际片长和受众阅读速度设定阈值", "按原字幕重算间隔、时长和字速，对照问题序号", False),
    "post.subtitle_retime": ("字幕首尾同步且中段无累计漂移", "用首尾对白定锚，区分固定偏移与速率差", "随片核对首中尾时码、总条数与裁切丢弃数", True),
    "post.subtitle_burn": ("字幕清晰可读，时码与画面同步", "预检字体覆盖和安全边距，用最长行试排", "播放首中尾和最长行，核对同步、缺字及遮挡", True),
    "post.chapters": ("章节有序，标题与起止覆盖约定区间", "按成片时间基准整理章节边界", "回读各格式，对照章节数、相邻边界和末章终点", False),
    "post.mux": ("首路音视频与选定软字幕或章节正确封装", "核对首路流、字幕编码、语言及片长", "探测流和章节数，实播切换字幕或跳章并查同步", True),
    "post.timeline": ("剪辑点、字幕和章节对齐项目帧率", "统一帧率和出点口径，核对素材引用", "回导时间线对比总帧数、剪辑点、字幕与章节", True),
    "video.inspect": ("区分编码尺寸和转正后的显示画幅", "明确所需流、旋转方向和像素比例", "用独立探测结果核对时长、帧率、画幅和音轨", False),
    "video.frame": ("截帧对应目标时刻，比例正确且细节清楚", "核对转正画幅和帧时间戳，避开无意的转场帧", "对照相邻源帧，复核时间点和输出像素尺寸", True),
    "video.contact_sheet": ("索引图均匀覆盖目标时段且时间可追溯", "按镜头密度规划行列，保留可辨识的缩略尺寸", "按时间表回查首中尾源帧和拼图位置", True),
    "video.trim": ("剪辑入出点准确，音画按需同步", "先对照源帧和波形定位边界", "逐帧比对首尾，复算片长并核对音轨状态", True),
    "video.join": ("片段按序衔接，转场和声音连贯", "统一画幅帧率，按最短片段核算转场重叠", "扣除重叠复算总帧，逐个回放接缝并核对音轨", True),
    "video.reframe": ("画幅和方向准确，主体比例自然", "按转正后的源画面定裁区和主体锚点", "探测宽高比，检查首中尾的主体、字幕及边缘", True),
    "video.export": ("成片编码规格达标，画面清晰且音轨符合约定", "从原片统一规划画幅、调色和淡化，单次编码", "探测编码、尺寸、帧率、时长和音轨，回放细节与转场", True),
    "video.grade": ("影调一致，亮暗层次保留", "选代表帧校准中性灰和高光，再统一风格", "对照源片和示波图，抽查肤色、暗部与高光剪切", True),
    "video.restore": ("噪点减少且运动细节自然", "先辨认隔行和噪点类型，用运动片段调节强度", "逐帧比较纹理、梳齿、拖影和锐化光边", True),
    "video.stabilize": ("抖动减轻且保留有意运镜", "用最大位移片段评估平滑量和边界余量", "对照原片回放转向及边缘，检查畸变、黑边与跳动", True),
    "video.mask": ("遮盖区域和生效时段符合约定", "核对转正后的坐标，确认固定矩形覆盖全程", "逐帧核对目标移动范围与遮盖启停边界", True),
    "video.overlay": ("叠加层位置、透明边缘及时段正确", "按底片画幅定位，预留主体与字幕空间", "在启停点和明暗背景检查边缘、位置与底片音轨", True),
    "video.speed": ("片长符合变速比例，保留的音轨同步保调", "按速度换算时长，明确输出帧率和音轨需求", "实测时长并回看运动节奏，核对音轨状态与音高", True),
    "video.scenes": ("镜头边界可定位，范围连续且截断可知", "以快切和渐变样段校准阈值及切点上限", "回看切点前后帧，抽查漏检和重复切点并核对截断", True),
    "video.soundtrack": ("配乐与画面同长，原声按需保留", "确定替换或混音，按画面节点算入点和淡化", "对照音视频首尾时间戳，回听卡点、峰值和原声", True),
    # Drawing, image processing and design
    "visual.resize": ("缩放后比例自然，主体清晰", "按用途选择等比、裁满或留边，先定位主体", "回读像素尺寸和内容框，原比例检查细节及透明边缘", True),
    "visual.resize_magick": ("缩放后比例自然，主体清晰", "按用途选择等比、裁满或留边，先定位主体", "回读像素尺寸和内容框，原比例检查细节及透明边缘", True),
    "visual.extend": ("扩边尺寸准确且原图区域不变", "按边缘纹理选择镜像、复制或纯色", "逐像素比对原图区域，放大检查四边接缝", True),
    "visual.composite": ("图层遮罩、位置和混合关系正确", "统一坐标和透明度，预查越界图层", "对照图层顺序和位置，检查交叠区及透明边缘", True),
    "visual.contact_sheet": ("多图编号有序且比例一致", "按素材比例选单元格与间距，预留标签空间", "比对原图顺序和位置表，抽查裁切及标签遮挡", True),
    "visual.key": ("前景轮廓完整，半透明边缘自然", "从背景取代表色，保留细发和浅色边缘作对照", "切换黑白底检查蒙版漏抠、色边和透明孔洞", True),
    "natron.key": ("前景轮廓完整，半透明边缘自然", "从背景取代表色，保留细发和浅色边缘作对照", "切换黑白底检查蒙版漏抠、色边和透明孔洞", True),
    "visual.tone": ("局部明暗协调，暗部和高光保留", "按原片直方图定曝光，保护蒙版外区域", "对比亮暗端剪切，检查蒙版接缝和局部偏色", True),
    "visual.palette": ("主色和占比反映可见图像", "先确认取色范围，按用途选颜色数", "核对占比总和，比较色卡与原图大色块", True),
    "visual.quantize": ("颜色受控且透明度和轮廓保留", "用关键色约束色板，兼顾渐变和小面积标记", "回读色数与透明通道，放大检查色带及轮廓", True),
    "visual.color_transfer": ("色调贴近参考且主体明度自然", "选取曝光相近的参考，限定迁移范围和亮度权重", "对比目标区域色彩分布，目检中性色与蒙版外变化", True),
    "visual.retouch": ("局部瑕疵消除，周边纹理连续", "从纹理方向和亮度相近处取样，控制羽化范围", "对照原图放大检查重复纹理、接缝和意外改动", True),
    "visual.compare": ("透明图像的可见误差及峰值位置可复查", "统一画布尺寸和对齐基准，区分放大图与原误差", "从源图重算峰值像素误差，对照差异图位置", False),
    "natron.merge": ("两层在线性光下按预定方式混合", "统一画幅与透明通道，核对前后景顺序", "抽取叠加像素复算混合值，检查半透明轮廓", True),
    "frontier.benchmark": ("同一基准下各方法和压力样例可复现", "固定种子、参考图和评价口径", "复算各样本相对基线的指标，核对重复实验一致性", False),
    "frontier.blind_denoise": ("降噪同时保留自然纹理和高反差边界", "先选平坦区和纹理区，限制单像素改变量", "比对噪声方差、细线和改动幅度，目检过度平滑", True),
    "frontier.peer_repair": ("孤立彩点减少，正常细节保留", "以细小高光与真实噪点对照设容差", "叠加改动蒙版检查误修，核对蒙版外像素", True),
    "frontier.relight": ("暗部层次清晰，亮部不过曝", "按光照变化尺度设半径并限制增益", "对照照明图和直方图，检查噪声、高光与光晕", True),
    "design.contrast": ("前景背景组合按指定阈值判定", "覆盖实际使用的文字、底色与交互状态", "按相对亮度重算临界组合，核对通过数与建议色", False),
    "design.icon_set": ("多尺寸图标完整清晰且留白一致", "用足够分辨率的源图预留轮廓边距", "解包核对尺寸与清单，原尺寸检查最小图标和放大项", True),
    "design.recolor": ("指定填色、描边和渐变精确换色", "区分需替换与保留的同色对象，核对映射", "比对替换数、未命中色及未指定对象的渲染结果", True),
    "design.separate": ("专色分版套准，复合效果接近原图", "确定纸色、专色表与透明阈值，保留细线", "逐版叠印比对校样，核对版数、漏色和未用色", True),
    "design.split_sheet": ("每份素材完整，编号和边距一致", "按透明间隙或实测网格定位切线", "核对数量并按清单回拼，检查断边和串图", True),
    "design.trace": ("矢量轮廓可编辑，关键形状与颜色保留", "按线稿或色块选描摹方式，先保护小字和孔洞", "同尺寸叠图核对轮廓，放大检查路径、孔洞及色差", True),
    "inkscape.export": ("导出范围、字形和画幅符合用途", "确认页面或对象边界，核实字体与可编辑性需求", "重开成品对照源图，检查边界、字形和输出规格", True),
    "inkscape.objects": ("对象、图层及文字边界可定位", "核对对象标识、变换和字体可用性", "按对象抽查实际渲染边界与数量", False),
    "krita.stack": ("图层顺序、透明度和合成外观保留", "统一画布和偏移，按遮挡关系排层", "重开分层画稿逐层显隐，对比合成图和尺寸", True),
    "krita.document": ("原生分层画稿可编辑，合成外观一致", "统一画布，明确层名、透明度和叠放顺序", "重开原生文档核对层数及显隐，比较合成图", True),
    "krita.preview": ("画稿层清单和预览来源可辨", "核对原稿版本，区分合成图和缩略图", "对照原稿核实图层及画布，比较预览实际像素", True),
    "flower.paint": ("水彩花瓣层次分明，纸纹自然", "先定画幅与花瓣密度，固定种子便于比较", "按成品尺寸检查花心、花瓣遮挡和纸纹", True),
    "flower.vector": ("分层矢量花卉轮廓清晰且可编辑", "按成品比例规划花瓣密度和层次", "重开矢量稿检查分层，叠加预览核对花形", True),
    "pattern.botanical": ("植物纹样边缘连续，节奏自然", "按用途定底色和单元大小，固定构图种子", "四向平铺检查接缝、重复节奏及矢量预览一致性", True),
    # Animation, effects and workflow graphs
    "animation.animatic": ("故事板节奏与镜头表一致", "按叙事节拍核对镜头顺序和各自停留帧数", "对照镜头表回放切点，复算总帧与时长", True),
    "animation.breakdown": ("原画顺序与停格时长可重建", "按源片最短曝光选择采样帧率", "依清单重组回放，对比源时长、丢帧和循环接缝", True),
    "animation.exposure": ("分层曝光和停格符合摄影表", "核对每层起始帧、停格长度和循环边界", "按摄影表抽查换画帧，回放检查漏帧与闪烁", True),
    "animation.ink": ("线条干净，透明墨线和色块边界完整", "标定纸色和墨色，核对闭合轮廓及填色点", "叠看墨线与色层，检查细线丢失、漏色和透明孔洞", True),
    "animation.motion": ("关键姿态准确，父子运动衔接自然", "先定锚点和关键帧，检查层级变换与缓动", "逐帧对照关键姿态和帧数，回放转折及首尾", True),
    "animation.onion_skin": ("前后帧套准，方向与距离易辨", "统一画布和定位点，分配前后帧颜色与衰减", "对照当前原画检查定位点和重影顺序", True),
    "animation.to_video": ("样片保留原动画节奏和底色", "按最短停格选择帧率，明确透明区底色", "探测帧率和时长，回看短曝光、补边与丢帧", True),
    "tahoma.level": ("透明帧连续编号，曝光时长一致", "按项目帧率核对原画顺序和停格长度", "重导帧序列对照曝光表，检查缺号与透明边缘", True),
    "vfx.bloom": ("高光扩散自然，主体细节保留", "按亮部层次选阈值，限制扩散半径和强度", "分看光层与合成图，检查高光剪切及暗部污染", True),
    "vfx.field": ("粒子和雾气有层次且不遮挡主体", "确定主体留白和景深，固定种子调密度", "分看效果层与合成图，核对遮挡、边界和颗粒尺度", True),
    "vfx.flare": ("星芒与鬼影呼应光源位置", "按画面光源定中心，控制亮度和反射尺度", "对照光源轴线检查鬼影方向和高光细节", True),
    "vfx.loop": ("粒子动效首尾连续，时长符合目标", "按循环周期设帧数和帧率，预留主体区域", "连续播放两轮，逐帧检查接缝、帧数和闪烁", True),
    "vfx.lut_apply": ("调色符合参考，层次和中性色受控", "确认查找表适用色域，用灰阶预估混合量", "对照灰阶和肤色样本，复查剪切、色带及蒙版外变化", True),
    "vfx.lut_create": ("三维查找表可回读且风格可复现", "按目标风格确定网格密度，用灰阶和色卡作基准", "回读网格点数，将标准色卡套表后比对预览", True),
    "vfx.rays": ("光束方向合理，遮挡关系清楚", "依据光源定位投射中心，检查遮光图对齐", "对照遮光边界检查漏光、方向和主体可见度", True),
    "vfx.shot": ("镜头特效时序稳定，音画按需同步", "锁定区间及帧率，以明暗代表帧校准效果", "解码核对帧数和音轨，回放首尾及快速运动处", True),
    "comfy.build": ("生成可复核的离线工作流图", "核对模型类型、参考图用途、潜空间尺寸和种子", "回读节点连线及采样参数，区分建图与实际出图", False),
    "comfy.validate": ("定位支持节点中的参数、连线和环路问题", "先核对工作流格式与支持的节点范围", "按连线复查类型与环路，区分结构通过和运行可用", False),
    "comfy.compare": ("按有效连线识别两图参数差异", "统一比较的输出分支与参数口径", "从输出反查输入链，核对差异项与等价分支", False),
    "comfy.variants": ("生成可对照的多组工作流及清单", "固定基线，明确仅需改变的参数和评审维度", "按清单回读各图，核对组合数、种子及非目标差异", True),
    # Games, 3D scenes and geometry
    "game.level_generate": ("关卡目标可达，步数预算匹配预期难度", "先定信标数、回路密度和最短路余量", "求解并回放最短路线，核对收集、出口、预算和难度", True),
    "game.level_check": ("区分可达、预算内可解与实际回放结果", "明确起点、信标、出口和步数上限", "独立回放解序列与给定操作，核对收集、终点和步数", False),
    "game.export_web": ("离线游戏可操作，可收集、通关和重开", "先验证关卡最短路线、步数预算及资源完整性", "离线试玩通关、耗尽步数与重开，对照回放和计步", True),
    "game.export_godot": ("可编辑关卡与精灵在目标引擎中正确衔接", "核对引擎版本、瓦片尺寸和精灵比例", "导入项目试玩，按最短路回放核对碰撞、收集与通关", True),
    "game.godot_level": ("重绘场景的网格、目标与可解性可复核", "核对场景坐标、瓦片标识及预算", "对照场景逐格复核，回放解序列并检查步数", False),
    "game.sprite_create": ("透明精灵轮廓清晰，循环姿态连贯", "按游戏显示比例定像素倍率和对比色", "原倍率连续回放，检查锚点漂移与透明边缘", True),
    "game.sprite_preview": ("预览节奏、透明帧表和时序一致", "核对帧序、播放速率及往返端点", "按清单重播两轮，比较首尾衔接、帧数和时长", True),
    "game.sprite_slice": ("切分帧完整，顺序和坐标准确", "按格宽高、外边距和间隔复算有效网格", "按索引回拼，比对各格源像素和帧数", False),
    "game.sprite_bridge": ("引擎素材帧序、节奏和缩放一致", "统一每单位像素、帧率及裁切矩形", "分别导入目标引擎，核对帧序、锚点和循环时长", True),
    "game.atlas_pack": ("图集帧矩形无重叠，透明边界可还原", "按采样方式设置边距和边缘扩展", "按清单解包逐帧比对源像素，核对越界和相交", False),
    "game.atlas_unpack": ("按清单完整还原精灵帧", "核实图集与坐标清单为同一版本", "对照索引核对数量、矩形与源图对应像素", False),
    "game.tilemap_export": ("地图、对象和邻接瓦片坐标一致", "统一格尺寸与坐标原点，核对对象标识", "重开地图对照关卡逐格核对边角、起点与出口", True),
    "blender.convert": ("静态模型转换保留约定几何和可支持属性", "按材质和几何交付要求选目标格式", "回导比较尺寸、轴向、面法线及可保留材质", True),
    "blender.render": ("主体完整入画，材质与背景可辨", "按模型包围盒定视角，检查背景与轮廓对比", "按输出尺寸检查裁切、暗部、材质和透明边缘", True),
    "blender.scene": ("模型几何、材质与渲染构图一致", "统一坐标和尺度，预排物体遮挡与相机角度", "重开模型核对位置和尺寸，比较渲染轮廓与材质", True),
    "blender.turntable": ("环绕一周构图稳定，循环无跳帧", "按最大投影范围留边，均匀分配相邻视角", "对照拼图连续播放两圈，检查裁边、帧序及首尾接缝", True),
    "flower.blender": ("立体花卉层次自然，模型与画像一致", "按花瓣数量和画幅预留轮廓空间", "旋转模型检查穿插和背面，对照画像核实构图", True),
    "three.inspect": ("网格统计和世界坐标范围可复算", "确认场景节点层级与坐标变换", "按变换后顶点重算包围盒，核对网格和三角面数", False),
    "three.extrude": ("挤出轮廓、通孔、倒角和纹理坐标正确", "统一轮廓方向，检查孔距和倒角余量", "回导核对范围与孔数，用网格纹理检查拉伸和法线", True),
    "three.sprites": ("各方向精灵居中，透明轮廓与循环连贯", "统一镜头仰角和主体范围，均匀分配方向", "按清单回放图集，检查帧数、中心漂移和接缝", True),
    "three.viewer": ("单页模型可旋转、缩放、切换镜头和保存快照", "按模型范围定初始视角和背景对比", "离线打开逐项交互，比对几何范围与快照", True),
    "cad.dxf_inspect": ("按实际解析范围报告图层、长度和边界", "确认图纸单位与模型空间，区分支持和跳过实体", "对照原图核对单位、实体数和跳过项，缺项时仅报局部范围", False),
    "cad.panel": ("面板图纸和网格的尺寸、孔位及体积一致", "统一毫米单位，核查孔径、边距和圆角干涉", "回读各格式核对外形、孔距和闭合性，复算体积", True),
    "cad.stl_inspect": ("网格开边、非流形边和绕向问题可定位", "确认单位和网格来源，区分封闭与开放表面", "复算共享边和包围盒，仅在闭合定向时核对体积", False),
    "cam.gcode_lint": ("只读报告可解析路径前缀与中断位置", "明确初始坐标与单位，限定离线语法检查范围", "核对完整标记和首处诊断，部分前缀仅统计已知段", False),
    "cam.path_report": ("离线折线范围、长度和匀速估时可复算", "统一坐标和速度单位，明确闭合条件与范围", "按段重算距离、越界区间和匀速时间", False),
    "freecad.step_inspect": ("STEP 单实体有效性与几何量可复核", "确认源单位、实体数和坐标基准", "独立核对有效性、包围盒、重心和体积", False),
    "freecad.step_convert": ("静态实体转换后几何偏差可量化", "保留源实体作基准，明确网格容差和编辑需求", "回导文档与网格，比较实体数、尺寸及体积相对误差", True),
    "freecad.angle_support": ("支架参数可编辑，孔位、直角和厚度一致", "核对尺寸约束、对称孔距和边距", "重开模型复核直角和孔位，比较解析体积与网格体积", True),
    "freecad.enclosure": ("盒体、板柱和窗口位置符合装配尺寸", "先核查壁厚、底厚、柱距和开口干涉", "重开模型核实间隙与实体有效性，比较解析和导出体积", True),
    # Office, documents, tables and text
    "office.fill": ("模板占位符完整替换，样式和版面保留", "先核对占位符及最长替换值，预留换行空间", "对照原版式逐页查看溢出，核对替换数、缺项和未用值", True),
    "word.create": ("文档层级清楚，段落和表格完整", "按标题级别组织内容，给长表和长词预留列宽", "重开并逐页检查分页、表格截断和标题层级", True),
    "word.extract": ("段落和表格顺序可追溯，页眉页脚可核对", "区分正文、表格和重复页眉页脚", "对照原文抽查首尾、跨页表格和非正文内容", True),
    "slides.create": ("宽屏幻灯片重点鲜明，正文与备注齐全", "按每页核心信息控制字量，长表拆页", "逐页渲染检查截断、重叠和字号，回读演讲备注", True),
    "slides.extract": ("按页提取文字、表格和演讲备注", "先区分可编辑文字、图片内文字及备注", "对照原片页数，抽查复杂页的读序、表格和备注", True),
    "excel.create": ("工作表、图表和筛选范围正确可编辑", "先定数据类型、标题行和图表引用范围", "重开核对行列数、筛选、冻结和图表引用，抽查显示", True),
    "excel.extract": ("按指定工作表和行段区分公式文本与缓存值", "先核对工作表、起始行和公式读取方式", "回查首尾单元格、日期与公式，核对行数和截断标记", False),
    "pdf.compose": ("合并后页序、方向和页面尺寸符合选页要求", "列出源页到成品页映射，核对旋转方向", "回读页数和尺寸，逐页对照渲染结果与选页映射", True),
    "pdf.extract": ("按选页保留文本与页面信息，明确无文本页", "核对页码范围，区分扫描图与可提取文字", "对照原页核查读序、旋转、页数及无文本页", True),
    "pdf.split": ("拆分后页序连续，末份保留余页", "按总页数和每份页数预列分段边界", "解包回读各份页数，顺序比对源页并核对总数", False),
    "table.profile": ("行列、缺失、重复及数值分布可复算", "确认编码、分隔符与表头，区分空值和零", "独立计数行列、空值及重复行，抽列复算极值", False),
    "table.clean": ("清洗规则可追溯，关键标识和有效行保留", "先定空值口径与去重键，保护前导零和长编号", "核算删行、去重和剩余数，抽查同键异值及类型变化", True),
    "table.convert": ("表格转换保留字段顺序和标识文本", "核对源编码和分隔符，明确日期与编号字段", "回读行列与关键值，核对前导零、换行和转义项", False),
    "table.aggregate": ("分组口径与统计值可复算", "统一单位、分组键和缺失值处理方式", "按原始记录重算分组数、总和与抽样中位数", False),
    "table.join": ("按约定键关联，匹配与未匹配记录可对账", "核对复合键类型、唯一性和关联方式", "按键复算匹配对数、左右孤立行及输出行数", False),
    "table.report": ("报表、文档和简报使用一致的统计口径", "先核清单位、分组、缺失值和展示范围", "从源表复算总数与排名，逐份检查图表、截断及版式", True),
    "data.convert": ("结构化数据转换保留键、类型和层级", "确认目标格式可表示原值，识别易混淆的字符串", "回读并递归比对键、数组顺序、节点类型和值", False),
    "data.validate": ("按支持的规则定位字段错误并标明截断", "核对规则子集和必填字段，准备正反样例", "用已知样例核对错误路径、有效标记和截断状态", False),
    "font.coverage": ("缺字清单对应目标文案的实际字符", "选准字体文件，纳入标点、数字和生僻字", "按字符映射逐项核查缺字与覆盖计数", False),
    "css.palette": ("色板与已解析的样式声明对应", "明确取色范围和颜色上限，区分声明与最终渲染", "回查原始声明、颜色总数和解析错误，核对色卡", True),
    "html.text": ("本地页面正文、标题和表格文本可读", "确认内容位于静态标记中，识别正文边界", "与源页面对照标题、段落顺序和表格单元格", True),
    "markdown.html": ("离线阅读页结构清楚，目录可定位", "统一标题层级，核查链接和图片依赖", "离线打开检查目录跳转、表格、代码块和省略项", True),
    "text.match": ("相似候选按分值排列，并列项明确", "用已知匹配与易混名称校准算法和阈值", "用标注样例复核漏配与误配，人工核查并列项", True),
    "barcode.create": ("条码符合选定码制且回读一致", "按码制核对字符、位数、校验位和留白", "独立解码成品，逐位核对内容与码制", False),
    "barcode.decode": ("可读条码的内容、码制和数量可核查", "保留完整静区和原始分辨率，校正明显倾斜", "对照画面逐个复扫，核查漏码、重复和字符", True),
    "qr.qrcode": ("二维码边界完整且回读内容一致", "按展示尺寸选模块大小、纠错级别和明暗对比", "按目标尺寸独立解码，逐字节比对内容和静区", False),
    "qr.segno": ("二维码边界完整且回读内容一致", "按展示尺寸选模块大小、纠错级别和明暗对比", "按目标尺寸独立解码，逐字节比对内容和静区", False),
    "ocr.prepare": ("扫描文字清晰，细笔画和边界保留", "按文字方向裁正，以最小字号试选对比度", "放大对照原图边缘、小字、细线和标点", True),
    "ocr.image": ("识别文字与原图区域对应，关键字段可核查", "按语种和版面选识别模式，校正倾斜并保留边距", "对照原图核查数字、专名、低置信词和读序", True),
    "ocr.searchable_pdf": ("扫描页顺序正确，隐藏文字层与图像对齐", "确认页序、方向、语种和分辨率", "逐页搜索已知词，检查选区对齐、复制顺序及页数", True),
    "diagram.analyze": ("可达性、回路、死路和最短路径可复算", "明确入口、目标与有向边，检查节点标识", "从入口独立遍历，复核不可达集和最短路径边数", False),
    "diagram.flowchart": ("流程连线语义清楚，图形与源文件可编辑", "先核对分支条件和回路，按主路径选择排版方向", "对照节点和边逐条追踪，检查标签遮挡与回导可编辑性", True),
    "diagram.mindmap": ("大纲层级保真，分支易读可编辑", "规范缩进，按分支长度和数量选择展开方向", "逐层核对父子关系，回导检查重叠、截断和可编辑性", True),
    # Search, prompt preparation and application testing
    "search.index": ("索引段落可追溯至源文件与位置", "核对文档范围、版本和可解析格式", "抽查各来源首尾段，核对文档数、段落数及位置", False),
    "search.local": ("离线命中带可核实的行号或数据位置", "确认索引与原文同版，加入领域同义词", "回查原文位置和上下文，验证相关性与引用范围", True),
    "search.web": ("结果相关且去重，关键结论有可追溯来源", "明确检索日期和术语，优先选原始发布方", "回查原文、出处和发布日期，交叉核实关键主张", True),
    "search.news": ("新闻来源和时间清楚，同一事件可区分转载", "限定主题和时间窗口，优先查事件原始通告", "回查原文，区分事件发生、发布与更新时间", True),
    "search.scholar": ("相关文献有可核实的作者、刊名与日期", "组合主题同义词，区分预印本与正式发表版本", "回查论文原页和标识，核对版本、方法及结论边界", True),
    "search.github": ("公开项目或讨论与需求相关且状态可查", "明确检索对象与排序依据，限定项目关键词", "回查原页、更新时间和维护状态，区分议题与已合并改动", True),
    "prompt.catalog": ("模型适配和示例来源可辨", "明确目标模型、接口与任务类型", "核对配置适用范围、资源来源与榜单时效", True),
    "prompt.compose": ("提示词保留关键约束，输出可按量表检验", "先列必达质量目标、交付格式与反例，再分配上下文", "逐项比对原要求，检查截断、配置回退及验收可执行性", True),
    "prompt.compare": ("各模型版本保留同一任务和评分口径", "固定上下文、必达条件和共用量表", "比对关键约束与截断情况，用同一案例盲评实际答复", True),
    "prompt.check": ("结构问题、证据缺口与人工评分分开呈现", "明确检查对象和输出约定，准备原始要求", "对照约定核查问题项，并独立核实答复中的证据", True),
    "androidlab.prepare": ("生成可复核的安卓回归包及测试计划", "核对包标识、签名基准和步骤断言，区分样例与自有包", "复核签名、断言和执行标记，单独记录实际模拟器结果", True),
    "appqa.android_manifest": ("清单标识、权限和系统版本差异清楚", "按目标设备和预期权限集建立比较基准", "对照原清单核查系统要求、权限差集和包标识", True),
    "appqa.apk": ("安装包身份、签名和设备兼容证据分列", "准备可信发布摘要、签名基准与目标设备信息", "逐项比对摘要、签名验证状态、权限及设备条件", True),
    "appqa.ipa": ("包标识、系统要求和隐私声明可核查", "列明目标设备、最低系统与可信包摘要", "回查原清单和摘要，单列待验证的签名与安装行为", True),
    "appqa.msix": ("清单身份、架构与分块完整性可复核", "核对目标系统和架构，准备可信包摘要", "独立比对清单和异常分块，另核平台签名", True),
    "appqa.readiness": ("本机测试工具和各项就绪条件可区分", "按目标平台列出所需工具与版本", "将实际可用工具逐项对照就绪清单，标明缺项", False),
    "appqa.test_report": ("测试总数、失败、跳过和慢用例可追溯", "选取同一次完整运行的原始报告", "按用例重算分类计数，核对失败、跳过和实际运行数", False),
    "appqa.flutter_test": ("实际运行的用例与失败位置可追溯", "核对项目版本、测试发现范围和运行时限", "比对退出码、报告和预期用例数，排除零执行与中断", False),
    "appqa.visual_diff": ("画面差异范围及超阈值比例可核查", "固定视口、字体和页面状态，限定合理忽略区", "复算变化像素占比，对照差异图复查关键区域", True),
    "nativeqa.audit": ("界面树中的可访问性与触控问题可定位", "按平台校准单位、缩放和最小触控范围", "核对快照控件标签与尺寸，在目标设备复核交互", True),
    "nativeqa.harness": ("生成可审阅的原生测试源码与步骤清单", "核对目标平台、控件标识及每步预期", "逐步映射源码与断言，另核实际执行记录", True),
    "nativeqa.replay": ("离线快照断言结果与步骤逐一对应", "对齐快照顺序、控件标识和预期状态", "按快照重算各步断言，对照报告和执行范围", False),
    "webqa.static": ("站内页面、锚点和资源引用问题可定位", "确认站点根目录和页面范围，区分静态与动态内容", "抽查引用目标及页数，回看警告并标出未覆盖交互", True),
    "webqa.browser": ("目标视口和关键交互均有可复查证据", "按真实使用场景列出视口、步骤与预期状态", "逐屏检查溢出、焦点和交互终态，对照断言与截图", True),
    # Code, inventory and report checks
    "quality.prettier": ("格式化副本保持语义，差异限于排版", "按源文件语法选择解析器与项目排版约定", "回读对比解析结果，复查差异并验证二次格式化无变化", False),
    "quality.ruff_format": ("Python 格式化保持程序语义且可重复", "核对目标解释器版本和项目行宽", "比较前后语法树与差异，核对二次格式化无变化", False),
    "quality.ruff_check": ("规则发现项有准确位置与分类", "按目标 Python 版本和质量要求选择规则集", "对照源行和规则复查，核对总数与分类统计", False),
    "quality.python_api_diff": ("公开签名增删与变化可追溯", "确认基准版本、候选版本和公开接口范围", "回查两版定义，用既有调用样例评估兼容性", True),
    "quality.python_imports": ("静态依赖关系和未解析范围可核查", "确认项目根目录、包边界和解释器版本", "对照导入语句复查环路、未解析项和语法错误", False),
    "defense.binary_info": ("静态格式、架构与文件大小可核对", "确认目标构建版本及预期平台", "对照发布清单复核格式、架构和字节数", False),
    "defense.checksum": ("文件摘要与可信基准的匹配状态明确", "确认基准来源、文件版本和摘要算法", "独立重算相同算法的摘要，逐位比对并核实字节数", False),
    "defense.licenses": ("许可声明、未知项与需复核项分列", "明确清单范围和允许列表，保留原始声明", "回查组件原始声明，核对未识别、跳过和待复核数", True),
    "defense.logs": ("日志级别、状态分类和异常行数可复算", "核对日志格式与统计区间，限定所需字段", "按原行抽查分类，核算空行、异常行与总行数", False),
    "defense.policy": ("已有策略报告按阈值给出可追溯判定", "明确警告处理方式和预期检查范围", "复算成功、失败、警告和跳过数，核对有效检查量", False),
    "defense.sarif": ("已有报告的级别计数和完整性可复核", "确认报告覆盖范围和判定阈值", "按原报告重算各级总数，核对中断和阈值触发项", False),
    "defense.sbom": ("物料清单列明组件版本、重复和遗漏", "选定与构建同版的依赖锁文件", "逐项核对组件版本，复算重复、跳过与纳入数", False),
    "defense.sbom_diff": ("两版清单增删、版本及声明变更可对账", "统一清单口径并核实基准方向", "按组件回查两版，核算增删、变化、未变与跳过数", False),
}


# Only the operations below interpret width/height as a pixel target. Never
# infer a canvas from unrelated widths (grid cells, line length, etc.).
_IMAGE = (1, 16384, 24_000_000)
_LAYER = (1, 8192, 24_000_000)
_VIDEO = (16, 4096, 16_777_216)
_ANIMATION = (1, 4096, 8_400_000)
_CANVAS = {
    "visual.resize": _IMAGE, "visual.resize_magick": _IMAGE,
    "krita.stack": _LAYER, "krita.document": _LAYER,
    "animation.animatic": _ANIMATION, "animation.exposure": _ANIMATION, "animation.motion": _ANIMATION,
    "video.reframe": _VIDEO, "video.join": _VIDEO, "video.export": _VIDEO, "post.timeline": _VIDEO,
    "comfy.build": (64, 2048, 4_194_304),
    "vfx.loop": (64, 4096, 2_100_000), "vfx.field": (64, 4096, 8_400_000),
}
_SQUARE = {
    "flower.paint": (256, 1600), "flower.vector": (256, 1600),
    "flower.blender": (256, 1600), "pattern.botanical": (256, 1600),
    "blender.render": (128, 2048), "blender.scene": (128, 2048),
    "blender.turntable": (128, 640), "three.sprites": (64, 512),
}
_RESIZE = {
    "fit": "等比缩放，尺寸上限",
    "pad": "等比留边，画布",
    "fill": "按锚点裁满画布",
}
_LIMITS = {
    "cad.dxf_inspect": "若有跳过实体，长度和范围仅代表已解析部分",
    "cad.stl_inspect": "若存在开边或绕向冲突，体积可能失真",
    "cam.gcode_lint": "遇到不支持的指令时仅有前缀统计，无法推定全程",
    "cam.path_report": "若存在加减速或停顿，匀速估时会偏离实际",
    "androidlab.prepare": "若只有准备包，仍缺少模拟器实际回归证据",
    "nativeqa.harness": "若只生成源码，仍缺少真实运行证据",
    "nativeqa.replay": "快照断言通过仍可能遗漏真机交互问题",
    "pdf.extract": "若页面仅有扫描图，需另行识别文字",
    "font.coverage": "字形映射齐全时仍可能存在连字和排版问题",
    "comfy.validate": "若只校验结构，模型可用性和成图质量仍待验证",
    "game.level_check": "若仅验证存在解，无法判定给定操作已通关",
    "search.local": "若索引早于源文件，引用位置可能已变化",
    "quality.python_imports": "若存在动态导入，静态图可能不完整",
    "video.mask": "若主体移出固定矩形，遮盖会失效",
    "freecad.step_convert": "若后续需参数化修改，静态转换无法恢复建模历史",
    "prompt.compose": "若上下文被截断，优先核对硬性要求和证据",
    "prompt.compare": "若各版本截断内容不同，评分可比性会下降",
}


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _bounded(value, low, high, *, integer=False):
    # Check the type first. References are unresolved here and bool is an int
    # subclass. Avoid rounding a fine-grained threshold into a different goal.
    if type(value) is int and low <= value <= high:
        return value
    if not integer and type(value) is float and low <= value <= high and round(value, 4) == value:
        return int(value) if value.is_integer() else value
    return None


def _pixel_target(op, target, value, risks):
    limits = _CANVAS[op]
    low, high, area = limits
    layout = _mapping(value("layout")).get if op == "video.export" else value
    w = _bounded(layout("width"), low, high, integer=True)
    h = _bounded(layout("height"), low, high, integer=True)
    if w is None or h is None:
        return target
    if w * h > area:
        risks.append("请求画幅超过单帧像素上限，需先确认可保真交付的方案")
        return target
    if (limits == _VIDEO or op == "vfx.loop") and (w % 2 or h % 2):
        risks.append("画幅宽高需为偶数，先核对补边与裁切范围")
        return target
    if op == "comfy.build" and (w % 8 or h % 8):
        risks.append("工作流宽高需为 8 的倍数")
        return target
    size = f"{w}×{h} 像素"
    if limits == _IMAGE:
        mode = value("mode")
        if type(mode) is not str or mode not in _RESIZE:
            return target
        if mode == "fill":
            risks.append("源图比例不同时，铺满可能裁掉主体边缘")
        return _RESIZE[mode] + " " + size + "，主体清晰"
    if op == "comfy.build":
        return target + "，节点设定画幅为 " + size
    if limits == _VIDEO and layout("mode") == "cover":
        risks.append("画幅比例不同时可能裁掉主体或边缘字幕")
    return target + "，" + size


def _subtitle_checks(op, value, params, check, risks):
    if op == "post.subtitle_qc":
        gap = _bounded(value("min_gap_ms"), 0, 5000, integer=True)
        cps = _bounded(value("max_cps"), 1, 200)
        if gap is not None:
            check += f"，间隔至少 {gap} 毫秒"
        if cps is not None:
            check += f"，每秒至多 {cps} 个非空白字符"
        low = _bounded(value("min_duration_ms"), 0, 60000, integer=True)
        high = _bounded(value("max_duration_ms"), 1, 35_999_990, integer=True)
        if low is not None and high is not None and low > high:
            risks.append("最短时长高于最长时长，需先统一阅读要求")
        if "media_duration_ms" not in params:
            risks.append("未给片长时，无法确认末句是否越过片尾")
    if op == "post.subtitle_retime":
        if "anchors" in params:
            speed = _bounded(value("speed"), 0.05, 20)
            shift = _bounded(value("offset_ms"), -35_999_990, 35_999_990, integer=True)
            if speed not in (None, 1) or shift not in (None, 0):
                risks.append("同步锚点与额外倍速或偏移互斥")
        if value("clip") is True:
            risks.append("超出区间的字幕可能被裁短或整句丢弃")
    if op in ("post.subtitle_write", "post.subtitle_retime", "post.subtitle_convert") and value("format") == "ass":
        risks.append("ASS 时码按 10 毫秒取整，极短字幕可能失去有效时长")
    return check


def criteria(op: str, spec: dict, params: dict | None = None) -> dict:
    """Describe what to aim for and verify, without predicting a pass or running it."""
    op = op if isinstance(op, str) else ""
    spec, params = _mapping(spec), _mapping(params)
    target, improve, check, human = _RULES.get(op, _DEFAULT)
    inputs = _mapping(spec.get("inputs"))

    def value(key):
        if key in params:
            return params[key]
        return _mapping(inputs.get(key)).get("default")

    risks = []
    if op in _CANVAS:
        target = _pixel_target(op, target, value, risks)
    if op in _SQUARE:
        size = _bounded(value("size"), *_SQUARE[op], integer=True)
        if size:
            label = "单帧" if op in ("blender.turntable", "three.sprites") else "图像"
            target += f"，{label} {size}×{size} 像素"
    if op in ("animation.motion", "animation.exposure", "vfx.loop"):
        frames = _bounded(value("frame_count"), 2, 360 if op == "vfx.loop" else 600, integer=True)
        fps = _bounded(value("fps"), 1, 60, integer=True)
        if frames and fps:
            check += f"，按 {frames} 帧和每秒 {fps} 帧复算时长"
    if op in ("sound.normalize", "sound.dialogue"):
        loudness = _bounded(value("target_lufs"), -36, -9)
        peak = _bounded(value("peak_dbtp"), -9, 0)
        span = _bounded(value("lra_lu"), 1, 50)
        if loudness is not None:
            target += f"，目标 {loudness} LUFS"
        if peak is not None:
            target += f"，真峰值上限 {peak} dBTP"
        if span is not None:
            target += f"，响度范围上限 {span} LU"
    if op == "sound.denoise" and value("residue") is True:
        target = "单独导出去除的声音，便于判断细节损失"
        check = "与原轨同位置试听残差，检查是否误去辅音、呼吸和尾音"
        risks.append("仅输出残差，若需降噪成品须切换输出方式")
    if op.startswith("post.subtitle_"):
        check = _subtitle_checks(op, value, params, check, risks)
    if op == "office.fill" and value("strict") is False:
        target = "已提供字段按原版式填充，缺项可追踪"
        risks.append("缺少字段值时，未填标签会留在成品中")
    if op == "game.level_generate" and _bounded(value("slack"), 0, 1) == 0:
        risks.append("预算等于最短路线，偏离最优解就没有纠错余量")
    if op == "vfx.loop" and value("transparent") is True:
        risks.append("透明通道仅在 PNG 帧包中保留，MP4 使用黑底")
    if op == "comfy.build" and "reference" in params:
        risks.append("参考图比例不同时，居中裁切可能影响构图")
    if op == "excel.extract" and value("formulas") == "cached":
        risks.append("若工作簿未重算，公式缓存可能缺失或过期")
    if op == "table.join" and value("allow_many") is True:
        risks.append("重复键匹配可能放大行数和汇总值")
    if op == "blender.convert" and value("format") in ("obj", "stl"):
        risks.append("该转换只交付几何，若需材质和纹理须另核格式")
    if op == "speech.transcribe" and value("translate_to_english") is True:
        target = "英文译文忠实原意，字幕与原声对齐"
        risks.append("跨语言翻译可能改变专名、数字和语气")
    if op in ("video.export", "video.join", "video.trim", "video.speed", "vfx.shot") and value("mute") is True:
        risks.append("已选择静音，若需原声须先核对音轨要求")
    if op in _LIMITS:
        risks.append(_LIMITS[op])
    if spec.get("network") is True:
        risks.append("来源失效或更新时需回查原文和日期")
    if spec.get("trusted_input") is True:
        risks.append("涉及项目或脚本时先确认授权范围和隔离环境")
    return {"target": target, "improve": improve, "check": check, "risks": risks[:3], "human": human}
