import random

import pytest

from app.text import batches, decode_txt, split_chapters, split_units


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-8-sig', 'gb18030', 'utf-16'])
def test_decode_preserves_chinese_and_newlines(encoding):
    text = '第一章 回家\r\n张三说：“你好。”\r\n'
    assert decode_txt(text.encode(encoding))[0] == text


@pytest.mark.parametrize('data', [b'', b'   ', b'\x00abc', b'\x01abc', b'\xff'])
def test_bad_upload_is_rejected(data):
    with pytest.raises(ValueError):
        decode_txt(data)


@pytest.mark.parametrize('text', [
    '没有章节标题的正文。', '\r\n第一章 起点\r\n张三说：“你好。”\r\n第二章 结尾\r\n完。',
    '序言\n第一回 出发\n一。\n第二回 归来\n二。', 'Chapter 1 Hello\nabc\nChapter 2 Bye\ndef',
])
def test_chapters_cover_source_once(text):
    chapters = split_chapters(text)
    assert ''.join(text[c['start']:c['end']] for c in chapters) == text
    assert chapters[0]['start'] == 0 and chapters[-1]['end'] == len(text)
    assert all(a['end'] == b['start'] for a, b in zip(chapters, chapters[1:]))


@pytest.mark.parametrize('text', [
    '张三说：“你好。”李四说：“好。”', '“好。”“好。”\n“好。”',
    '张三说：「他说『马上出发』。」\n完。', '他回答："可以。"\n',
    '未闭合：“你好\n下一行。', '😀张三说：“' + '长句。' * 300 + '”\n', '\n\t  ',
])
def test_units_cover_source_and_keep_positions(text):
    units = split_units(text, offset=37)
    assert ''.join(u.raw_text for u in units) == text
    assert all(text[u.start - 37:u.end - 37] == u.raw_text for u in units)
    assert all(len(u.raw_text) <= 240 for u in units)
    assert all(a.end == b.start for a, b in zip(units, units[1:]))
    flattened = [u for batch in batches(units, 500) for u in batch]
    assert flattened == units


def test_repeated_dialogue_is_not_deduplicated():
    assert [u.text for u in split_units('“好。”“好。”') if u.type == 'dialogue'] == ['好。', '好。']


def test_random_quote_patterns_never_drop_characters():
    rng = random.Random(1729)
    for _ in range(200):
        text = ''.join(rng.choice('张三你好。\n“”「」『』" 😀') for _ in range(rng.randrange(1, 500)))
        units = split_units(text)
        assert ''.join(u.raw_text for u in units) == text
        assert all(text[u.start:u.end] == u.raw_text for u in units)
