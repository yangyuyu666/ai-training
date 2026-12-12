"""位置均为解码后 source_text 的 Python Unicode 字符下标，左闭右开，不改写原文。"""
import re
from dataclasses import dataclass


HEADING = re.compile(
    r'^[ \t\u3000]*(?:第[零〇一二三四五六七八九十百千万两\d]+[章节回卷部篇][^\r\n]{0,70}'
    r'|chapter[ \t]+\d+[^\r\n]{0,70})[ \t]*\r?$', re.MULTILINE | re.IGNORECASE
)
OPEN_QUOTES = {'“': '”', '「': '」', '『': '』', '"': '"'}
SHORT_QUOTE = re.compile(r'[\u4e00-\u9fff]{2,8}')
SPEECH_BEFORE = re.compile(r'(?:说|道|喊|叫|问|答|言|嚷|吼|喝|念|自忖|思量|嘀咕|吩咐|命令|[：:])[\s，,]*$')
SPEECH_AFTER = re.compile(r'^[，,。！!？?\s]*[\u4e00-\u9fff]{0,8}(?:说|问|答|喊|叫|嚷|吼|道)(?:[，。！？：\s]|$)')
TERM_BEFORE = re.compile(r'(?:名为|名叫|取名|称为|俗称|叫做|题为|写着|刻着|印着|题作|所谓的?|'
                         r'(?:使出|施展|使|施|运用|使用|祭出)(?:了)?(?:一?个|一招|一种)?)\s*$')
TERM_AFTER = re.compile(r'^\s*(?:这(?:[一二两三四五六七八几]个?)?|[二两三四五六七八几]个?)(?:个)?(?:字|词|术语|称号|名字)')


ANNOUNCEMENT = re.compile(
    r'(?:系统|平台|全服)(?:宣布|公告|通知|提示|广播)[：:]\s*(?:[“「『"][^”」』"\n]{1,24}[”」』"]\s*(?:和|与|、|及)\s*)?$')
WRITTEN = re.compile(r'(?:写|刻|印|画|留下)(?:下|出|着)?(?:了)?(?:一?个|一?行|一?串)?\s*$')
SOUND = re.compile(r'(?:噗[嗤通]?|扑哧|砰|咔嚓|哐当|轰隆|叮咚|啪|咚|嘭|哗啦)[！!。…]*')
SOUND_ACTION = re.compile(r'^[^。！？\n]{0,18}(?:喷|呛|摔|破碎|炸响|撞|砸|落地|倒地|响起|一声)')
MESSAGE_CUE = re.compile(r'(?:发(?:来|出|给|过来|过去|了)?|收到|回复|回了|传来)[^。？！\n]{0,14}'
                         r'(?:短信|信息|消息|微信|私信|电邮|邮件)[^\n]{0,28}$')
MESSAGE_LINE = re.compile(r'^[ \t　]*[-—－][ \t　]*(?![-—－])(?=\S)')
GROUP_CUE = re.compile(r'(旁人|众人|大家|大伙儿?|人群|众[人客宾生]|他们|她们)(?:便|又|接着|一起|齐声|纷纷|都|跟着){0,4}'
                       r'(?:(?:说|问|答|喊|叫|嚷|欢呼|起哄)道?|道)[，,：:\s]*$')
SINGLE_CUE = re.compile(r'(?:其中)?(?:一位|一个|一名)([^，。！？：、\n“”『』「」]{1,10}?)(?:便|又|接着)?'
                        r'(?:(?:说|问|答|喊|叫|嚷)道?|道)[，,：:\s]*$')
NON_SPEECH = {'notice', 'written', 'sound', 'label'}
# 限定为整行起始的双标记，避免把一般的引号、时间或列表当作聊天。
CHANNEL_LINE = re.compile(
    r'^[ \t　]*(?:『[^』\r\n]{1,16}』|【[^】\r\n]{1,16}】|\[[^\]\r\n]{1,16}\])[ \t　]*'
    r'(?:\[(?P<name>[^\]\r\n]{1,80})\]|【(?P<wide>[^】\r\n]{1,80})】)'
    r'[ \t　]*[：:][ \t　]*(?P<body>[^\s\r\n][^\r\n]*)(?:\r?\n|$)', re.M)
LABEL_AFTER = re.compile(r'^\s*(?:的?(?:表情包?|图标|按钮|标题|选项卡|菜单项)|'
                         r'(?:这)?(?:几|[一二两三四五六七八九十\d]+)个大?字)')


def quote_hint(text: str, start: int, end: int, *, extended: bool = True,
               handles=()) -> str | None:
    """只对完整、无句读的短引语补充提示。优先保护前置和后置的说话提示。"""
    token = text[start + 1:end - 1].strip()
    before, after = text[max(0, start - 64):start], text[end:end + 32]
    if extended:
        if (ANNOUNCEMENT.search(before) and re.fullmatch(r'[\w·.-]{1,24}', token)
                and (re.match(r'^\s*(?:和|与|、|及)\s*[“「『"]', after)
                     or re.search(r'[”」』"]\s*(?:和|与|、|及)\s*$', before))):
            return 'notice'
        if (WRITTEN.search(before) and re.fullmatch(r'[\w·]{1,12}',token)
                and re.match(r'^\s*(?:这(?:几|一|两)?个?)?(?:字|词)',after)):
            return 'written'
        if (SOUND.fullmatch(token) and SOUND_ACTION.match(after)
                and not SPEECH_BEFORE.search(before) and not SPEECH_AFTER.match(after)):
            return 'sound'
        if not SPEECH_BEFORE.search(before) and not SPEECH_AFTER.match(after):
            if (token in handles and re.search(r'(?:这个|那个|玩家|昵称|账号|网名)\s*$', before)
                    and re.match(r'^\s*(?:是|正是|就是|的|这名|这个)', after)):
                return 'label'
            if (re.fullmatch(r'[^。！？!?，,：:\r\n]{1,48}', token)
                    and LABEL_AFTER.match(after)):
                return 'label'
    if not SHORT_QUOTE.fullmatch(token):
        return None
    before, after = text[max(0, start - 20):start], text[end:end + 20]
    if SPEECH_BEFORE.search(before) or SPEECH_AFTER.match(after):
        return None
    if TERM_BEFORE.search(before) or TERM_AFTER.match(after):
        return 'term'
    return 'ambiguous'


@dataclass(frozen=True)
class Unit:
    unit_id: int
    start: int
    end: int
    raw_text: str
    text: str
    type: str
    unbalanced: bool = False
    quote_hint: str | None = None
    speaker_hint: str | None = None

    def prompt_dict(self):
        item = {'unit_id': self.unit_id, 'type': self.type, 'text': self.raw_text}
        if self.quote_hint:
            item['quote_hint'] = self.quote_hint
        if self.speaker_hint:
            item['speaker_hint'] = self.speaker_hint
        return item


def decode_txt(data: bytes) -> tuple[str, str]:
    if b'\x00' in data and not data.startswith((b'\xff\xfe', b'\xfe\xff')):
        raise ValueError('文件包含空字节，请确认是 UTF-8、GB18030 或带 BOM 的 UTF-16 TXT')
    encodings = ['utf-16'] if data.startswith((b'\xff\xfe', b'\xfe\xff')) else ['utf-8-sig', 'gb18030']
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if not text.strip() or '\x00' in text:
            raise ValueError('文本为空或不是有效的 TXT 文件')
        if any(ord(c) < 32 and c not in '\r\n\t\f' for c in text):
            raise ValueError('文件包含异常控制字符，请另存为 UTF-8 TXT')
        return text, encoding
    raise ValueError('无法识别文本编码，请另存为 UTF-8 TXT 后重试')


def split_chapters(text: str) -> list[dict]:
    headings = list(HEADING.finditer(text))
    if not headings:
        return [{'title': '正文', 'start': 0, 'end': len(text)}]
    result = []
    if headings[0].start() > 0:
        # 包括空白前缀，以保证所有章节拼接后严格等于原文。
        result.append({'title': '序言', 'start': 0, 'end': headings[0].start()})
    for i, heading in enumerate(headings):
        result.append({'title': heading.group().strip(), 'start': heading.start(),
                       'end': headings[i + 1].start() if i + 1 < len(headings) else len(text)})
    return result


def split_units(text: str, offset: int = 0, max_chars: int = 240, *, classify_quotes: bool = True,
                extended: bool = True, chat: bool = True) -> list[Unit]:
    """先识别成对引号，再在各类型内部切短。上下文另传，不重复产生输出。"""
    spans = []
    narration_start = 0
    quote_start = None
    stack = []
    channels = {}
    handles = set()
    i = 0
    while i < len(text):
        char = text[i]
        if (chat and extended and classify_quotes and not stack and (i == 0 or text[i-1] == '\n')
                and (line := CHANNEL_LINE.match(text, i))
                and (sender := (line['name'] or line['wide']).strip())
                and line.start('body') - i < max_chars):
            if narration_start < i:
                spans.append((narration_start, i, 'narration', False))
            channels[i] = (sender, line.start('body'))
            handles.add(sender)
            spans.append((i, line.end(), 'channel', False))
            i = narration_start = line.end()
            continue
        if stack:
            if char == stack[-1]:
                stack.pop()
                if not stack:
                    spans.append((quote_start, i + 1, 'dialogue', False))
                    narration_start = i + 1
                    quote_start = None
            elif char in OPEN_QUOTES:
                stack.append(OPEN_QUOTES[char])
        elif char in OPEN_QUOTES:
            if narration_start < i:
                spans.append((narration_start, i, 'narration', False))
            quote_start = i
            stack.append(OPEN_QUOTES[char])
        i += 1
    if stack:
        spans.append((quote_start, len(text), 'dialogue', True))
    elif narration_start < len(text):
        spans.append((narration_start, len(text), 'narration', False))
    units = []
    for start, end, kind, unbalanced in spans:
        hint = None
        speaker_hint = None
        if classify_quotes and kind == 'dialogue' and not unbalanced and end - start <= max_chars:
            hint = quote_hint(text, start, end, extended=extended, handles=handles)
            if extended and hint not in NON_SPEECH and hint != 'term':
                prefix = text[max(0,start-36):start]
                if match := SINGLE_CUE.search(prefix):
                    speaker_hint = '个体：' + match[1]
                elif match := GROUP_CUE.search(prefix):
                    speaker_hint = '群体：' + match[1]
        cursor = start
        while cursor < end:
            limit = min(cursor + max_chars, end)
            # 短旁白按段落断开；长片段优先选后半段的句末边界。
            newline = text.find('\n', cursor, limit)
            if kind == 'narration' and newline >= 0:
                stop = newline + 1
            elif limit < end:
                boundaries = [m.end() + cursor for m in re.finditer(r'[。！？!?；;\n]', text[cursor:limit])]
                suitable = [p for p in boundaries if p >= cursor + max_chars // 2]
                stop = suitable[-1] if suitable else limit
            else:
                stop = end
            raw = text[cursor:stop]
            spoken = raw.strip()
            usage, effective = hint, kind
            if kind == 'channel':
                sender, body = channels[start]
                speaker_hint = '账号：' + sender
                effective, usage = 'dialogue', 'channel'
                spoken = text[max(cursor, body):stop].strip()
            elif kind == 'dialogue':
                spoken = spoken.strip('“”「」『』"').strip()
                if hint in NON_SPEECH or hint == 'term':
                    effective = 'narration'
            elif extended and classify_quotes and cursor > 0 and text[cursor-1] == '\n':
                previous = text[max(0, cursor-100):cursor].rstrip()
                marker = MESSAGE_LINE.match(raw)
                if (marker and MESSAGE_CUE.search(previous) and not re.search(r'(?:没有|没|未|不曾)发',previous[-36:])
                        and (stop == len(text) or raw.endswith('\n'))):
                    effective, usage, spoken = 'dialogue', 'message', raw[marker.end():].strip()
            units.append(Unit(len(units), offset + cursor, offset + stop, raw, spoken,
                              effective, unbalanced, usage, speaker_hint))
            cursor = stop
    return units


def batches(units: list[Unit], max_chars: int):
    batch, size = [], 0
    for unit in units:
        if batch and (size + len(unit.raw_text) > max_chars or len(batch) >= 100):
            yield batch
            batch, size = [], 0
        batch.append(unit)
        size += len(unit.raw_text)
    if batch:
        yield batch
