"""Lyrics to speech sounds. The aligner hears sounds, not letters, so every word is spelled the way it is said.

The rules do not have to be perfect: the aligner knows which sounds are easily taken for each other, and most of a word is enough to place it.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

KANA, HAN, HANGUL, CYRILLIC, GREEK = r"\u3041-\u309f\u30a0-\u30ff\uff66-\uff9f", r"\u3400-\u4dbf\u4e00-\u9fff\u3005\u3007", r"\uac00-\ud7a3", r"\u0400-\u04ff", r"\u0370-\u03ff\u1f00-\u1fff"
_JA, _HAN, _KO = re.compile(f"[{KANA}]"), re.compile(f"[{HAN}]"), re.compile(f"[{HANGUL}]")

cmudict_path: Path | None = None                         # set by models.py


# ---------------------------------------------------------------- English
_ARPA = dict(AA="ɑː", AE="æ", AH="ʌ", AO="ɔː", AW="aʊ", AY="aɪ", B="b", CH="tʃ", D="d", DH="ð", EH="ɛ", ER="ɜː", EY="eɪ", F="f", G="ɡ", HH="h", IH="ɪ", IY="iː", JH="dʒ",
             K="k", L="l", M="m", N="n", NG="ŋ", OW="oʊ", OY="ɔɪ", P="p", R="ɹ", S="s", SH="ʃ", T="t", TH="θ", UH="ʊ", UW="uː", V="v", W="w", Y="j", Z="z", ZH="ʒ")
_WEAK = {"AH0": "ə", "ER0": "ɚ", "IY0": "i"}


@lru_cache(1)
def _cmudict() -> dict[str, list[str]]:
    out = {}
    if cmudict_path and cmudict_path.exists():
        for line in cmudict_path.read_text(encoding="utf-8").splitlines():
            w, *p = line.split("#")[0].split() or [""]
            if w and "(" not in w:
                out[w] = [_WEAK.get(q) or _ARPA[q.rstrip("012")] for q in p]
    return out


# Longest first. For words the dictionary does not have: names, slang, stretched words.
_EN_RULES = [("tch", "tʃ"), ("sch", "s k"), ("tion", "ʃ ə n"), ("sion", "ʒ ə n"), ("ough", "oʊ"), ("igh", "aɪ"), ("eigh", "eɪ"), ("ch", "tʃ"), ("sh", "ʃ"), ("th", "θ"), ("ph", "f"), ("wh", "w"), ("ck", "k"), ("ng", "ŋ"), ("qu", "k w"),
             ("ee", "iː"), ("ea", "iː"), ("oo", "uː"), ("ou", "aʊ"), ("ow", "oʊ"), ("oa", "oʊ"), ("oi", "ɔɪ"), ("oy", "ɔɪ"), ("ai", "eɪ"), ("ay", "eɪ"), ("ey", "i"), ("ie", "iː"), ("au", "ɔː"), ("aw", "ɔː"), ("ew", "uː"), ("ar", "ɑː ɹ"), ("or", "ɔː ɹ"), ("er", "ɚ"), ("ir", "ɜː"), ("ur", "ɜː"),
             ("a", "æ"), ("b", "b"), ("c", "k"), ("d", "d"), ("e", "ɛ"), ("f", "f"), ("g", "ɡ"), ("h", "h"), ("i", "ɪ"), ("j", "dʒ"), ("k", "k"), ("l", "l"), ("m", "m"), ("n", "n"), ("o", "oʊ"), ("p", "p"), ("r", "ɹ"), ("s", "s"), ("t", "t"), ("u", "ʌ"), ("v", "v"), ("w", "w"), ("x", "k s"), ("y", "i"), ("z", "z")]


def _apply(word: str, rules: list[tuple[str, str]]) -> list[str]:
    """Longest matching rule at every place. A rule may look around: (?=...) and (?<=...) work."""
    out, i = [], 0
    compiled = _compiled(id(rules), rules)
    while i < len(word):
        for rx, ph in compiled:
            m = rx.match(word, i)
            if m and m.end() > i:
                out += ph.split()
                i = m.end()
                break
        else:
            i += 1
    return out


_cache: dict[int, list] = {}


def _compiled(key: int, rules) -> list:
    if key not in _cache:
        _cache[key] = [(re.compile(a), b) for a, b in rules]
    return _cache[key]


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()


def _number(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")
    if 1100 <= n < 2000 or 2010 <= n < 2100:             # years
        return _number(n // 100) + " " + (_number(n % 100) if n % 100 > 9 else "oh " + _ONES[n % 100] if n % 100 else "hundred")
    if n < 1000:
        return _ONES[n // 100] + " hundred" + (" " + _number(n % 100) if n % 100 else "")
    if n < 1_000_000:
        return _number(n // 1000) + " thousand" + (" " + _number(n % 1000) if n % 1000 else "")
    return " ".join(_ONES[int(c)] for c in str(n))


def english(word: str) -> list[str]:
    if any(c.isdigit() for c in word):
        out = []
        for part in re.findall(r"\d+|[a-z']+", word):
            out += [s for w in _number(int(part)).split() for s in english(w)] if part.isdigit() else english(part)
        return out
    d = _cmudict()
    bare = word.strip("'")
    tries = [word, bare, bare.replace("'", "")]
    if bare.endswith("in"):
        tries.append(bare + "g")                         # singin'
    short = re.sub(r"(.)\1{2,}", r"\1", bare)            # sooooo
    tries += [re.sub(r"(.)\1{2,}", r"\1\1", bare), short]
    for t in tries:
        if t in d:
            return d[t]
    if "-" in word:
        return [s for w in word.split("-") for s in english(w) if w]
    m = re.fullmatch(r"(.{2,5}?)\1+(.{0,3})", bare)     # lalala, yeahyeah, ohohoh
    if m and m.group(1) in d:
        n = (len(bare) - len(m.group(2))) // len(m.group(1))
        return d[m.group(1)] * n + (english(m.group(2)) if m.group(2) else [])
    for end, add in (("'s", ["z"]), ("s", ["z"]), ("ed", ["d"]), ("ing", ["ɪ", "ŋ"]), ("'ll", ["l"]), ("'d", ["d"])):
        if bare.endswith(end) and bare[: -len(end)] in d:
            return d[bare[: -len(end)]] + add
    return _apply(short, _EN_RULES)


# ---------------------------------------------------------------- languages that are written close to how they are said
V = "aeiouyäöüáéíóúàèìòùâêîôûãõ"
RULES: dict[str, list[tuple[str, str]]] = {
    "de": [("tsch", "tʃ"), ("sch", "ʃ"), (r"chs", "k s"), (r"(?<=[aou])ch", "x"), (r"ch", "ç"), (r"\bsp", "ʃ p"), (r"\bst", "ʃ t"), ("ck", "k"), ("ph", "f"), ("qu", "k v"), ("tz", "ts"), ("dt", "t"), ("th", "t"), ("ng", "ŋ"), ("nk", "ŋ k"),
           ("ieh?", "iː"), ("ei|ai|ey|ay", "aɪ"), ("eu|äu", "ɔø"), ("au", "aʊ"), ("aa|ah", "aː"), ("ee|eh", "eː"), ("oo|oh", "oː"), ("uh", "uː"), ("ih", "iː"), ("öh", "øː"), ("üh", "yː"), ("äh", "ɛː"), (r"ig\b", "ɪ ç"),
           (r"er\b", "ɐ"), (r"e[nm]\b", "ə n"), (r"el\b", "ə l"), (r"e\b", "ə"), ("ß|ss", "s"), (f"s(?=[{V}])", "z"), ("s", "s"), ("z", "ts"), ("v", "f"), ("w", "v"), ("j", "j"), ("x", "k s"), (r"b\b", "p"), (r"d\b", "t"), (r"g\b", "k"),
           ("c", "k"), ("q", "k"), ("y", "yː"), ("ä", "ɛ"), ("ö", "ø"), ("ü", "y"), ("a", "a"), ("e", "ɛ"), ("i", "ɪ"), ("o", "ɔ"), ("u", "ʊ"), ("r", "ɾ"), ("bb|b", "b"), ("dd|d", "d"), ("ff|f", "f"), ("gg|g", "ɡ"), ("h", "h"), ("kk|k", "k"), ("ll|l", "l"), ("mm|m", "m"), ("nn|n", "n"), ("pp|p", "p"), ("tt|t", "t")],
    "es": [("ch", "tʃ"), ("ll", "ʎ"), ("rr", "r"), (r"\br", "r"), ("qu", "k"), ("gu(?=[eiéí])", "ɡ"), ("gü", "ɡ w"), ("g(?=[eiéí])|j", "x"), ("c(?=[eiéí])|z", "s"), ("ñ", "ɲ"), ("h", ""), ("x", "k s"), (r"y\b", "i"), ("y", "ʝ"), ("c|k|q", "k"), ("v|b|w", "β"),
           ("u(?=[aeoáéó])", "w"), ("i(?=[aeouáéóú])", "j"), ("[aá]", "a"), ("[eé]", "e"), ("[ií]", "i"), ("[oó]", "o"), ("[uúü]", "u"), ("d", "ð"), ("f", "f"), ("g", "ɡ"), ("l", "l"), ("m", "m"), ("n", "n"), ("p", "p"), ("r", "ɾ"), ("s", "s"), ("t", "t")],
    "it": [("sch", "s k"), ("sc(?=[eièéì])", "ʃ"), ("ch|cch", "k"), ("gh", "ɡ"), ("gli", "ʎ"), ("gn", "ɲ"), ("cc?i(?=[aou])", "tʃ"), ("cc?(?=[eièéì])", "tʃ"), ("gg?i(?=[aou])", "dʒ"), ("gg?(?=[eièéì])", "dʒ"), ("qu", "k w"), ("zz?", "ts"), ("h", ""), ("cc?|k", "k"), ("[aà]", "a"), ("[eèé]", "e"), ("[iìî]", "i"), ("[oòó]", "o"), ("[uù]", "u"),
           ("bb?", "b"), ("dd?", "d"), ("ff?", "f"), ("gg?", "ɡ"), ("ll?", "l"), ("mm?", "m"), ("nn?", "n"), ("pp?", "p"), ("rr?", "r"), ("ss?", "s"), ("tt?", "t"), ("vv?|w", "v"), ("j|y", "j"), ("x", "k s")],
    "pt": [("lh", "ʎ"), ("nh", "ɲ"), ("ch", "ʃ"), ("ss|ç", "s"), ("rr", "ʁ"), (r"\br", "ʁ"), ("qu(?=[eiéí])", "k"), ("qu", "k w"), ("gu(?=[eiéí])", "ɡ"), ("g(?=[eiéí])|j", "ʒ"), ("c(?=[eiéí])", "s"), ("ão|am\\b", "ɐ̃ʊ̃"), ("ãe", "ɐ̃ ɪ"), ("[aâã][mn](?![aeiou])", "ɐ̃"), ("ã", "ɐ̃"), ("õe", "ɔ̃ ɪ"), ("[oôõ][mn](?![aeiou])", "ɔ̃"), ("ou", "o"), ("h", ""), ("x", "ʃ"),
           (f"(?<=[{V}])s(?=[{V}])|z", "z"), (r"s", "s"), (r"o\b", "ʊ"), (r"e\b", "i"), ("[aáàâ]", "a"), ("[eéê]", "e"), ("[ií]", "i"), ("[oóôõ]", "o"), ("[uúü]", "u"), ("c|k|q", "k"), ("b", "b"), ("d", "d"), ("f", "f"), ("g", "ɡ"), ("l", "l"), ("m", "m"), ("n", "n"), ("p", "p"), ("r", "ɾ"), ("t", "t"), ("v|w", "v"), ("y", "i")],
    "fr": [(r"\b([ldmtsc])es\b", None), (r"(?<=[^\W\d_])es\b", ""), (r"(?<=..)ent\b", ""), (r"(?<=..)e\b", ""), ("eaux?|aux?", "o"), ("oin", "w ɛ̃"), ("ien", "j ɛ̃"), ("ill", "i j"), ("ail", "a j"), ("eil", "ɛ j"), ("gn", "ɲ"), ("ch", "ʃ"), ("ph", "f"), ("qu", "k"), ("gu(?=[eiéèê])", "ɡ"), ("g(?=[eiéèêy])e?|j", "ʒ"), ("c(?=[eiéèêy])|ç|ss", "s"),
           (f"(?:[ae][mn])(?![{V}mn])", "ɑ̃"), (f"(?:ain|ein|aim|[iy][mn])(?![{V}mn])", "ɛ̃"), (f"o[mn](?![{V}mn])", "ɔ̃"), (f"u[mn](?![{V}mn])", "œ̃"), ("oi|oy", "w a"), ("ou|où", "u"), ("[eœ]u|œ", "ø"), ("ai|ei|è|ê|ë", "ɛ"), (r"é|e[rz]\b|ée", "e"),
           (f"(?<=[{V}])s(?=[{V}])|z", "z"), (r"[dtsxzp]+\b", ""), ("h", ""), ("tt?", "t"), ("[aàâ]", "a"), ("e", "ə"), ("[iîïy]", "i"), ("[oô]", "o"), ("[uûù]", "y"), ("bb?", "b"), ("cc?|k", "k"), ("dd?", "d"), ("ff?", "f"), ("gg?", "ɡ"), ("ll?", "l"), ("mm?", "m"), ("nn?", "n"), ("pp?", "p"), ("rr?", "ʁ"), ("s", "s"), ("v|w", "v"), ("x", "k s")],
    "ru": [(a, b) for a, b in zip("а б в г д е ж з и й к л м н о п р с т у ф х ц ч ш щ ы э я ё ю і ї є ґ".split(), "a b v ɡ d j|ɛ ʒ z i j k l m n o p r s t u f x ts tɕ ʃ ɕ ɨ ɛ j|a j|o j|u i j|i j|ɛ ɡ".replace("|", "_").split())],
    "el": [("ου", "u"), ("αι", "e"), ("ει|οι|υι", "i"), ("μπ", "b"), ("ντ", "d"), ("γκ|γγ", "ɡ"), ("τζ", "dʒ"), ("[αά]", "a"), ("β", "v"), ("γ", "ɣ"), ("δ", "ð"), ("[εέ]", "e"), ("ζ", "z"), ("[ηήιίϊυύϋ]", "i"), ("θ", "θ"), ("κ", "k"), ("λ", "l"), ("μ", "m"), ("ν", "n"), ("ξ", "k s"), ("[οόωώ]", "o"), ("π", "p"), ("ρ", "r"), ("[σς]", "s"), ("τ", "t"), ("φ", "f"), ("χ", "x"), ("ψ", "p s")],
}
RULES["fr"] = [r for r in RULES["fr"] if r[1] is not None]
RULES["ru"] = [(a, b.replace("_", " ")) for a, b in RULES["ru"]]
# everything else in Latin letters: read it as it stands
_PLAIN = [("sh|ş|š|ś", "ʃ"), ("ch|ç|č|ć|cz", "tʃ"), ("sz", "ʃ"), ("zh|ž|ż|ź|rz", "ʒ"), ("ng", "ŋ"), ("ny|ñ|ń", "ɲ"), ("kh", "x"), ("th", "t"), ("ph", "f"), ("qu", "k v"), ("[aáàâăą]", "a"), ("[åôóòoő]", "o"), ("[eéèêëęě]", "e"), ("[iíìîïıy]", "i"), ("[uúùûūů]", "u"), ("[öøœ]", "ø"), ("[üű]", "y"), ("[äæ]", "ɛ"),
          ("b", "b"), ("c", "k"), ("[dđ]", "d"), ("f", "f"), ("[gğ]", "ɡ"), ("h", "h"), ("j", "j"), ("[kq]", "k"), ("[lł]", "l"), ("m", "m"), ("n", "n"), ("p", "p"), ("[rř]", "r"), ("[sß]", "s"), ("[tţț]", "t"), ("v|w", "v"), ("x", "k s"), ("z", "z")]


# ---------------------------------------------------------------- Japanese
_K = {}                                                  # katakana -> (sounds, romaji)
_VOW = {"a": "a", "i": "i", "u": "ɯ", "e": "e", "o": "o"}
for row, cons, rom in (("アイウエオ", "", ""), ("カキクケコ", "k", "k"), ("ガギグゲゴ", "ɡ", "g"), ("サシスセソ", "s", "s"), ("ザジズゼゾ", "z", "z"), ("タチツテト", "t", "t"), ("ダヂヅデド", "d", "d"), ("ナニヌネノ", "n", "n"),
                       ("ハヒフヘホ", "h", "h"), ("バビブベボ", "b", "b"), ("パピプペポ", "p", "p"), ("マミムメモ", "m", "m"), ("ラリルレロ", "ɾ", "r")):
    for k, v in zip(row, "aiueo"):
        _K[k] = ([cons, _VOW[v]] if cons else [_VOW[v]], rom + v)
_K |= {"シ": (["ɕ", "i"], "shi"), "ジ": (["dʑ", "i"], "ji"), "チ": (["tɕ", "i"], "chi"), "ツ": (["ts", "ɯ"], "tsu"), "ヂ": (["dʑ", "i"], "ji"), "ヅ": (["z", "ɯ"], "zu"), "フ": (["f", "ɯ"], "fu"), "ヤ": (["j", "a"], "ya"), "ユ": (["j", "ɯ"], "yu"), "ヨ": (["j", "o"], "yo"),
       "ワ": (["w", "a"], "wa"), "ヰ": (["i"], "i"), "ヱ": (["e"], "e"), "ヲ": (["o"], "o"), "ン": (["n"], "n"), "ヴ": (["b", "ɯ"], "vu")}
for lead, (cons, rom) in {"キ": ("k j", "ky"), "ギ": ("ɡ j", "gy"), "シ": ("ɕ", "sh"), "ジ": ("dʑ", "j"), "チ": ("tɕ", "ch"), "ヂ": ("dʑ", "j"), "ニ": ("ɲ", "ny"), "ヒ": ("ç", "hy"), "ビ": ("b j", "by"), "ピ": ("p j", "py"), "ミ": ("m j", "my"), "リ": ("ɾ j", "ry")}.items():
    for small, v in (("ャ", "a"), ("ュ", "u"), ("ョ", "o"), ("ェ", "e")):
        _K[lead + small] = ([*cons.split(), _VOW[v]], rom + v)
for lead, cons, rom in (("フ", "f", "f"), ("ウ", "w", "w"), ("ヴ", "b", "v"), ("ツ", "ts", "ts"), ("テ", "t", "t"), ("デ", "d", "d"), ("ト", "t", "t"), ("ド", "d", "d"), ("ク", "k w", "kw")):
    for small, v in (("ァ", "a"), ("ィ", "i"), ("ゥ", "u"), ("ェ", "e"), ("ォ", "o")):
        _K[lead + small] = ([*cons.split(), _VOW[v]], rom + v)


def hiragana_up(text: str) -> str:
    return "".join(chr(ord(c) + 96) if "\u3041" <= c <= "\u3096" else c for c in text)


def kana(text: str) -> tuple[list[str], str]:
    """Kana -> (sounds, romaji in Hepburn spelling)."""
    s, out, rom, i, double = hiragana_up(unicodedata.normalize("NFKC", text)), [], "", 0, False
    while i < len(s):
        c = s[i]
        if c == "ー":
            if rom and rom[-1] in "aiueo":
                rom += rom[-1]
            i += 1
            continue
        if c == "ッ":
            double = True
            i += 1
            continue
        got = _K.get(s[i:i + 2]) if i + 1 < len(s) else None
        step = 2 if got else 1
        got = got or _K.get(c) or _K.get({"ァ": "ア", "ィ": "イ", "ゥ": "ウ", "ェ": "エ", "ォ": "オ", "ャ": "ヤ", "ュ": "ユ", "ョ": "ヨ", "ヮ": "ワ", "ヵ": "カ", "ヶ": "ケ"}.get(c, ""))
        i += step
        if not got:
            continue
        ph, r = got
        if double and r[0] not in "aiueon":
            rom += "t" if r.startswith("ch") else r[0]
        double = False
        if r[0] in "aiueoy" and rom.endswith("n") and out and out[-1] == "n":
            rom += "'"                                   # kin'en, not kinen
        rom += r
        for p in ph:
            if not (out and out[-1] == p and p in _VOW.values()):        # a held vowel is one sound
                out.append(p)
    return out, rom


_sudachi = None


def _tokens(text: str) -> list[tuple[str, str, str]]:
    """(surface, reading in katakana, part of speech) of Japanese text."""
    global _sudachi
    if _sudachi is None:
        from sudachipy import Dictionary, SplitMode

        _sudachi = (Dictionary(dict="small").create(), SplitMode.C)
    tok, mode = _sudachi
    return [(m.surface(), m.reading_form(), m.part_of_speech()[0]) for m in tok.tokenize(text, mode)]


def japanese(text: str) -> list[tuple[str, list[str], str]]:
    """[(text, sounds, romaji)] word by word. Endings stay with their verb, so that nothing is chopped up."""
    out: list[list] = []
    for surface, reading, pos in _tokens(text):
        if not surface.strip():
            if out:
                out[-1][0] += surface
            continue
        if re.search(r"[A-Za-z]", surface) and not _JA.search(surface):
            out.append([surface, english(surface.lower()), surface, pos])
            continue
        if re.fullmatch(f"[{KANA}]+", surface):
            reading = surface                            # sung as written: なんにも, not the dictionary's reading
        if pos == "助詞" and surface in ("は", "へ"):
            reading = {"は": "ワ", "へ": "エ"}[surface]
        ph, rom = kana(reading)
        if not ph:                                       # punctuation, or a sign nobody sings
            if out:
                out[-1][0] += surface
            else:
                out.append([surface, [], "", pos])
            continue
        # 助動詞 (た, ない) and て/で/ば belong to the word before them
        if out and out[-1][1] and ((pos == "助動詞" and out[-1][3] in ("動詞", "形容詞")) or pos == "接尾辞" or (out[-1][3] == "動詞" and pos == "助詞" and surface in ("て", "で", "ば", "ちゃ", "たり", "ながら")) or out[-1][3] == "接頭辞") and len(out[-1][0]) + len(surface) <= 8 and not out[-1][0][-1].isspace():
            last = out[-1]
            if last[0].endswith(("っ", "ッ")) and ph[0] not in _VOW.values():
                rom = ("t" if rom.startswith("ch") else rom[0]) + rom
            last[0], last[1], last[2], last[3] = last[0] + surface, last[1] + ph, last[2] + rom, pos if last[3] == "接頭辞" else last[3]
        else:
            out.append([surface, ph, rom, pos])
    return [(a, b, c) for a, b, c, _ in out]


# ---------------------------------------------------------------- Korean and Chinese
_L = "k k n t t ɾ m p p s s - tɕ tɕ tɕ k t p h".split()
_LR = "g kk n d tt r m b pp s ss - j jj ch k t p h".split()
_M = "a|ɛ|j a|j ɛ|ʌ|e|j ʌ|j e|o|w a|w ɛ|w e|j o|u|w ʌ|w e|w i|j u|ɯ|ɯ i|i".split("|")
_MR = "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split()
_T = "- k k k n n n t l k m l l l p l m p p t t ŋ t t k t p t".split()
_TR = "- k k k n n n t l k m l l l p l m p p t t ng t t k t p t".split()
_LINK = {1: 0, 2: 1, 4: 2, 7: 3, 8: 5, 16: 6, 17: 7, 19: 9, 20: 10, 22: 12, 23: 14, 24: 15, 25: 16, 26: 17}      # a final before a silent initial is spoken with the next vowel


def korean(word: str) -> tuple[list[str], str]:
    syl = [(c // 588, c % 588 // 28, c % 28) for c in (ord(x) - 0xAC00 for x in word if "\uac00" <= x <= "\ud7a3")]
    ph, rom = [], ""
    for i, (a, b, c) in enumerate(syl):
        if _L[a] != "-":
            ph.append(_L[a])
            rom += _LR[a]
        ph += _M[b].split()
        rom += _MR[b]
        if c:
            if i + 1 < len(syl) and syl[i + 1][0] == 11 and (c in _LINK or c == 27):
                if c != 27:                              # ㅎ is silent there: 좋아 is joa
                    syl[i + 1] = (_LINK[c], *syl[i + 1][1:])
            else:
                ph.append(_T[c])
                rom += _TR[c]
    return ph, rom


_ZI = {"b": "p", "p": "p", "m": "m", "f": "f", "d": "t", "t": "t", "n": "n", "l": "l", "g": "k", "k": "k", "h": "x", "j": "tɕ", "q": "tɕh", "x": "ɕ", "zh": "ts.", "ch": "ts.h", "sh": "s.", "r": "ʐ", "z": "ts", "c": "tsh", "s": "s", "y": "j", "w": "w"}
_ZF = {"a": "a", "o": "o", "e": "ə", "i": "i", "u": "u", "v": "y", "ü": "y", "ai": "a i", "ei": "e i", "ao": "ɑ u", "ou": "o u", "an": "a n", "en": "ə n", "ang": "ɑ ŋ", "eng": "ə ŋ", "ong": "u ŋ", "er": "ɑ ɹ", "ia": "j a", "ie": "j ɛ", "iao": "j ɑ u", "iu": "j o u", "ian": "j ɛ n", "in": "i n", "iang": "j ɑ ŋ", "ing": "i ŋ", "iong": "j u ŋ",
       "ua": "w a", "uo": "w o", "uai": "w a i", "ui": "w e i", "uan": "w a n", "un": "w ə n", "uang": "w ɑ ŋ", "ue": "y ɛ", "ve": "y ɛ", "üe": "y ɛ"}


def chinese(text: str) -> list[tuple[str, list[str], str]]:
    from pypinyin import Style, pinyin

    plain = [p[0] for p in pinyin(text, style=Style.NORMAL)]
    marked = [p[0] for p in pinyin(text, style=Style.TONE)]
    out = []
    if len(plain) != len(text):                          # it keeps runs of other signs together
        plain, marked = ([pinyin(c, style=s)[0][0] for c in text] for s in (Style.NORMAL, Style.TONE))
    for c, p, t in zip(text, plain, marked):
        m = re.fullmatch(r"(zh|ch|sh|[bpmfdtnlgkhjqxrzcsyw]?)([a-zü]+)", p)
        ph = [x for x in (_ZI.get(m.group(1), ""), *_ZF.get(m.group(2), "ə").split()) if x] if m and _HAN.match(c) else []
        out.append((c, ph, t if ph else ""))
    return out


# ---------------------------------------------------------------- one door for all of them
LATIN = {"en", "de", "es", "it", "pt", "fr"}


def guess(text: str) -> str:
    """Language of lyrics from their letters, as far as letters tell."""
    n = max(1, len(re.findall(r"\w", text)))
    if len(_JA.findall(text)) > 0.08 * n:
        return "ja"
    if len(_KO.findall(text)) > 0.15 * n:
        return "ko"
    if len(_HAN.findall(text)) > 0.15 * n:
        return "zh"
    for lang, rng in (("ru", CYRILLIC), ("el", GREEK)):
        if len(re.findall(f"[{rng}]", text)) > 0.3 * n:
            return lang
    words = re.findall(r"[^\W\d_]+", text.lower())
    small = {"en": "the and you i to a me my in it is of on that we your be all for so", "de": "ich und du die der nicht das ist wir es mir dich ein mich so zu wie auf mein", "es": "que de no la y el en te me mi es un lo se tu con por una yo", "fr": "je et de la tu que le les pas des est un on dans moi en mon c qui",
             "it": "che di e non la il un mi per in ti una sei più con io ma lo", "pt": "que não eu de e o você me meu um uma do da no na é pra em"}
    score = {k: sum(w in v.split() for w in words) for k, v in small.items()}
    best = max(score, key=score.get)
    return best if score[best] >= 0.08 * max(1, len(words)) else "xx" if words else "en"


def tidy(word: str) -> str:
    w = unicodedata.normalize("NFKC", word).lower().replace("\u2019", "'").replace("\u2018", "'").replace("`", "'")
    return re.sub(r"[^\w'\- ]|_", "", w).strip("- ")


def latin(word: str, lang: str) -> list[str]:
    w = tidy(word)
    if not re.search(r"\w", w):
        return []
    if re.search(f"[{CYRILLIC}]", w):
        return _apply(w, RULES["ru"])
    if re.search(f"[{GREEK}]", w):
        return _apply(w, RULES["el"])
    if lang == "en" or w.isdigit():
        return english(w)
    if lang == "fr":
        head, _, tail = w.rpartition("'")                # l'amour, qu'il
        if head:
            return _apply(head + "a", RULES["fr"])[:-1] + latin(tail, lang)
        if re.fullmatch("[ldmtsc]es", w):
            return _apply(w[0], RULES["fr"]) + ["e"]
    return _apply(re.sub(r"(.)\1{2,}", r"\1", w.replace("'", "")), RULES.get(lang, _PLAIN))


def spell(line: str, lang: str) -> list[tuple[str, list[str], str]]:
    """One line of lyrics -> [(text with its spaces and punctuation, sounds, how to say it in Latin letters or "")]."""
    line = re.sub(r"\s+", " ", unicodedata.normalize("NFC", line)).strip()
    out: list[tuple[str, list[str], str]] = []
    asian = f"[{KANA}{HAN}]"
    for piece in re.findall(rf"{asian}(?:(?:{asian}|[^\w\s]|\s(?={asian}))*{asian})?[^\w\s]*\s*|\S+?(?={asian})|\S+\s*", line):
        if re.search(asian, piece):
            words = japanese(piece) if lang != "zh" or _JA.search(piece) else chinese(piece)
        elif _KO.search(piece):
            words = [(piece, *korean(piece))]
        else:
            words = [(piece, latin(piece, lang if lang in LATIN or lang == "xx" else "en"), "")]
        for t, ph, rom in words:
            if ph or not out:
                out.append((t, ph, rom))
            else:                                        # punctuation hangs on to the word before it
                out[-1] = (out[-1][0] + t, *out[-1][1:])
    if len(out) > 1 and not out[0][1]:                   # an opening quote hangs on to the word after it
        out[1] = (out[0][0] + out[1][0], *out[1][1:])
        out = out[1:]
    return out


def has_latin_reading(lang: str) -> bool:
    return lang in ("ja", "ko", "zh")
