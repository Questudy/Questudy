// 진행 중인 지도 만들기 작업 ID. 화면을 옮기거나 새로 고쳐도 지도 만들기 화면이 이어서 보여 줄 수 있게 남겨 둔다.
const KEY = 'questudy.pendingJob';

export function rememberJob(id: string): void {
  localStorage.setItem(KEY, id);
}

export function forgetJob(): void {
  localStorage.removeItem(KEY);
}

export function pendingJob(): string | null {
  return localStorage.getItem(KEY);
}
