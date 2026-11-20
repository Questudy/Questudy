# LLM에 전달할 문제 생성 프롬프트를 만드는 함수 
def build_question_prompt(document_id, page_texts, question_count, difficulty):

    # 지원하는 난이도와 출제 기준 정의
    difficulty_rules = {
        "하": "개념과 용어를 확인하는 문제",
        "중": "개념 간 차이와 관계를 비교하는 문제",
        "상": "배운 내용을 새로운 상황에 적용하거나 추론하는 문제"
    }

    # 지원하지 않는 난이도인지 확인
    if difficulty not in difficulty_rules:
        raise ValueError("난이도는 하, 중, 상 중 하나여야 합니다.")

    # 요청한 문제 수가 올바른지 확인
    if type(question_count) is not int or question_count < 1:
        raise ValueError("문제 수는 1 이상의 정수여야 합니다.")

    # PDF 페이지별 텍스트를 하나의 문자열로 구성
    page_content = "\n\n".join(
        f"[페이지 {page}]\n{text}"
        for page, text in sorted(page_texts.items())
    )

    # LLM에 전달할 프롬프트 작성 
    prompt = f"""
다음 PDF 자료를 바탕으로 객관식 문제를 생성하세요.

문서 ID: {document_id}
생성할 문제 수: {question_count}
난이도: {difficulty}
출제 기준: {difficulty_rules[difficulty]}

규칙:
1. 정확히 {question_count}개의 문제를 생성하세요.
2. 각 문제는 하나의 정답만 가져야 합니다.
3. 각 문제에는 2개 이상의 보기를 포함하세요.
4. PDF에 근거가 있는 내용만 사용하세요.
5. 정답 인덱스는 0부터 시작합니다.
6. source_page에는 실제 PDF 페이지 번호를 기록하세요.
7. source_excerpt에는 해당 페이지에 존재하는 원문을 정확히 복사하세요.
8. 출력은 JSONL 형식으로 작성하세요.
9. 설명이나 마크다운 코드 블록 없이 JSON 객체를 한 줄에 하나씩 출력하세요.
10. 모든 문제에 다음 필드를 포함하세요.

필수 필드:
id, document_id, difficulty, question, options,
answer_index, explanation, source_page, source_excerpt

PDF 내용:
{page_content}
"""

    return prompt

if __name__ == "__main__":
    prompt = build_question_prompt(
        document_id="doc001",
        page_texts={1: "CPU는 연산을 수행한다."},
        question_count=2,
        difficulty="하"
    )

    print(prompt)

