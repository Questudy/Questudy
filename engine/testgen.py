"""PDF에서 뽑은 텍스트로 '테스트용' 빈칸 문제를 만든다. AI가 아니다.

AI 문제 생성(QS-6)이 연결되기 전에 엔진 확인 페이지에서 내 PDF로 게임 흐름을 시험해 보기 위한 도구다.
원문 문장의 명사 하나를 빈칸으로 바꾸고, 같은 자료의 다른 명사를 오답 보기로 쓴다. 명사는 형태소 분석 없이
어림한다: 자료 어딘가에서 분명한 조사(을·를·의·에 …)가 붙어 나왔거나, 약한 조사(는·만·로 …, 용언 뒤에도 붙음)와
함께 나오면서 조사 없이도 나온 낱말, 그리고 영문 약어(CPU, PCB). 근거 쪽번호·발췌는
원문 그대로이므로 QS-5 검사(쪽번호 범위·발췌 일치)를 그대로 통과한다. 문제의 학습 품질은 보장하지 않는다.
결과는 AI 결과 JSON과 같은 QS-5 문제 객체(dict)이므로 같은 경로(load_question_sets)로 검사해 쓴다.
"""

from __future__ import annotations

import random
import re

MAX_QUESTIONS_PER_DOCUMENT = 36  # 지도 영역 상한(전투 노드 12개 × 몬스터 3마리)
MAX_PER_SENTENCE = 2
BLANK = "＿＿＿"

_WORD = re.compile(r"[가-힣A-Za-z][가-힣A-Za-z0-9]+")
_SENTENCE_END = re.compile(r"(?<=[.?!。])\s+")
# 낱말 끝의 조사. 긴 것부터 떼며, 남는 부분이 2자 이상일 때만 뗀다 (결과→결 같은 오분리 방지)
_PARTICLES = sorted(
    ["은", "는", "이", "가", "을", "를", "의", "에", "에서", "으로", "로", "와", "과", "도", "만", "까지", "부터",
     "에게", "에는", "에도", "에서는", "으로는", "로는", "이나", "보다", "처럼", "마다", "이라는", "라는",
     "이라고", "라고", "으로부터", "로부터", "에서의", "과의", "와의", "이란", "에의"],
    key=len, reverse=True,
)
# 용언·부사처럼 보이는 끝 (빈칸으로 쓰지 않는다)
_NOT_NOUN_ENDINGS = (
    "다", "는", "한", "된", "하고", "되고", "하며", "되며", "하면", "되면", "하여", "되어", "게", "히",
    "하", "되", "하기", "되기", "받기", "시키",  # 접근하(는), 실행되(는), 할당받기(를) 같은 용언 어간
)
_WEAK_PARTICLES = {"는", "만", "로", "으로", "도", "이나"}  # 용언 뒤에도 붙는 끝 (기다리는, 단순하지만, 곧바로)
_STOPWORDS = {
    "가지", "하나", "자체", "자신", "사이", "정도", "부분",
    "그리고", "하지만", "또한", "그러나", "따라서", "이러한", "그러한", "이런", "그런", "경우", "때문", "통해", "위해",
    "대한", "관한", "다음", "이것", "그것", "자주", "매우", "가장", "모든", "각각", "여러", "다른", "같은", "있음", "없음",
}


class NotEnoughTextError(Exception):
    """자료에서 테스트 문제를 2개 이상 만들 수 없을 때 (스캔본 등)."""

    code = "not_enough_text"

    def __init__(self, title: str) -> None:
        self.message = (
            f"'{title}'에서 글자를 충분히 읽지 못해 테스트 문제를 만들 수 없어요. "
            "글자를 선택할 수 있는 PDF인지 확인해 주세요."
        )
        super().__init__(self.message)

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


def _split(token: str) -> tuple[str, str]:
    """낱말 → (조사를 뗀 말, 뗀 조사 중 마지막 것 또는 ''). 겹친 조사(연산으로도)는 두 번까지, 복수 '들'도 뗀다."""
    base, found = token, ""
    for _ in range(2):
        particle = next((p for p in _PARTICLES if base.endswith(p) and len(base) - len(p) >= 2), None)
        if particle is None:
            break
        base, found = base[: -len(particle)], particle
    if found and base.endswith("들") and len(base) > 2:
        base = base[:-1]
    return base, found


def _usable(base: str) -> bool:
    return base not in _STOPWORDS and not base.endswith(_NOT_NOUN_ENDINGS) and 2 <= len(base) <= 15


def _sentences(text: str) -> list[str]:
    result = []
    for line in text.splitlines():
        for piece in _SENTENCE_END.split(line.strip()):
            piece = piece.strip()
            if 10 <= len(piece) <= 160 and len(_WORD.findall(piece)) >= 3:
                result.append(piece)
    return result


def make_test_questions(
    document_id: str,
    pages: dict[int, str],
    *,
    title: str = "",
    seed: int = 0,
    limit: int = MAX_QUESTIONS_PER_DOCUMENT,
) -> list[dict]:
    """쪽별 텍스트로 QS-5 형식 빈칸 문제 목록을 만든다. 2개 미만이면 NotEnoughTextError."""
    rng = random.Random(f"{seed}:{document_id}")
    sentences = [(page, sentence) for page in sorted(pages) for sentence in _sentences(pages[page])]
    strong, weak, bare = set(), set(), set()
    for _, sentence in sentences:
        for match in _WORD.finditer(sentence):
            base, particle = _split(match.group())
            (bare if not particle else weak if particle in _WEAK_PARTICLES else strong).add(base)
    nouns = strong | (weak & bare) | {w for w in bare if w.isascii() and w.isupper()}
    found: list[tuple[int, str, list[str]]] = []  # (쪽, 문장, 빈칸 후보)
    pool: list[str] = []
    for page, sentence in sentences:
        words = []
        for match in _WORD.finditer(sentence):
            word = _split(match.group())[0]
            if word in nouns and _usable(word) and word not in words:
                words.append(word)
        if words:
            found.append((page, sentence, words))
            pool.extend(w for w in words if w not in pool)

    questions: list[dict] = []
    for page, sentence, words in found:
        for answer in sorted(words, key=len, reverse=True)[:MAX_PER_SENTENCE]:
            wrong = [w for w in pool if w != answer and w not in answer and answer not in w]
            if not wrong:
                continue
            options = [answer, *rng.sample(wrong, min(3, len(wrong)))]
            rng.shuffle(options)
            number = len(questions) + 1
            questions.append(
                {
                    "id": f"test-{document_id[:8]}-{number:03d}",
                    "document_id": document_id,
                    "difficulty": "하",
                    "question": f"[테스트] 빈칸에 알맞은 말은? — {sentence.replace(answer, BLANK)}",
                    "options": options,
                    "answer_index": options.index(answer),
                    "explanation": f"원문 {page}쪽: {sentence} (PDF 문장으로 자동으로 만든 테스트 문제입니다.)",
                    "source_page": page,
                    "source_excerpt": sentence,
                    "concept": answer,
                }
            )
            if len(questions) >= limit:
                return questions
    if len(questions) < 2:
        raise NotEnoughTextError(title or document_id)
    return questions
