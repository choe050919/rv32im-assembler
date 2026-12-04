"""PDF 20쪽 '반드시 잡아야 하는 오류' 와 그 밖의 오류가 실제로 잡히는지 본다.

각 경우는 (설명, 소스, 오류 메시지에 들어 있어야 할 말, 오류가 나야 할 줄).
실행: python tests/test_errors.py   (저장소 최상위에서)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from rvasm import Assembler  # noqa: E402

CASES = [
    ('미정의 라벨', 'j nowhere\n', '정의되지 않은 심볼', 1),
    ('중복 라벨', 'loop: nop\nloop: nop\n', '중복 라벨', 2),
    ('addi 즉시값 범위 초과', 'addi t0, t0, 5000\n', '범위', 1),
    ('addi 음수 경계 초과', 'addi t0, t0, -2049\n', '범위', 1),
    ('로드 오프셋 범위 초과', 'lw t0, 4096(sp)\n', '범위', 1),
    ('스토어 오프셋 범위 초과', 'sw t0, -2049(sp)\n', '범위', 1),
    ('shamt 범위 초과', 'slli t0, t0, 32\n', 'shamt', 1),
    ('lui 범위 초과', 'lui t0, 0x100000\n', '범위', 1),
    ('csrrsi uimm5 범위 초과', 'csrrsi x0, mstatus, 32\n', 'uimm5', 1),
    ('분기 거리 초과', 'beq a0, a1, far\n.space 4096\nfar: nop\n', '분기 거리', 1),
    ('분기 홀수 오프셋', 'beq a0, a1, odd\n.byte 0\nodd: .byte 0\n', '홀수', 1),
    ('피연산자 개수', 'add t0, t1\n', '피연산자 개수', 1),
    ('잘못된 레지스터 x32', 'lw x32, 0(sp)\n', '잘못된 레지스터', 1),
    ('잘못된 레지스터 이름', 'add t0, t1, t7\n', '잘못된 레지스터', 1),
    ('알 수 없는 명령 (F 확장)', 'fadd.s f0, f1, f2\n', '알 수 없는 명령', 1),
    ('지원하지 않는 지시어', '.section .rodata\n', '지원하지 않는 지시어', 1),
    ('.bss 안의 .word', '.bss\n.word 1\n', '.bss', 2),
    ('.bss 안의 명령', '.bss\nnop\n', '.bss', 2),
    ('.equ 재정의', '.equ A, 1\n.equ A, 2\n', '재정의', 2),
    ('.byte 값 범위 초과', '.data\n.byte 256\n', '범위', 2),
    ('.half 값 범위 초과', '.data\n.half 65536\n', '범위', 2),
    ('li 32비트 초과', 'li t0, 0x100000000\n', '32비트', 1),
    ('정렬 안 된 명령', '.byte 1\nnop\n', '4의 배수', 2),
    ('fence 인자', 'fence rw, rw\n', '피연산자가 없음', 1),
    ('CSR 이름 오타', 'csrr t0, mstatuss\n', '정의되지 않은 심볼', 1),
    ('미리 정의 심볼 재정의', '_stack_top: nop\n', '미리 정의된', 1),
]


def main():
    failed = 0
    for desc, src, needle, line in CASES:
        asm = Assembler('<test>', src)
        ok = asm.run()
        hit = [m for ln, m in asm.errors if needle in m and ln == line]
        if ok or not hit:
            failed += 1
            print(f'FAIL  {desc}: 기대 "{needle}" @{line}행, 실제 {asm.errors}')
        else:
            print(f'PASS  {desc}: {line}행 {hit[0]}')
    # 오류가 있으면 .bin 을 만들지 않는다 (main 경로 확인)
    import rvasm
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'bad.s')
        with open(p, 'w', encoding='utf-8') as f:
            f.write('nop\nj nowhere\n')
        rc = rvasm.main([p])
        made = os.path.exists(os.path.join(d, 'bad.bin'))
        if rc != 1 or made:
            failed += 1
            print(f'FAIL  오류 시 출력 없음: rc={rc}, bin 생성={made}')
        else:
            print('PASS  오류가 있으면 .bin 을 만들지 않음 (종료 코드 1)')
    total = len(CASES) + 1
    print(f'{total - failed}/{total} 통과')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
