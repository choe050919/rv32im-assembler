"""과제 PDF 에 적힌 기계어 값과 어셈블러 출력을 맞춰 본다.

실행: python tests/test_pdf.py   (저장소 최상위에서)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from rvasm import Assembler  # noqa: E402


def words(src):
    asm = Assembler('<test>', src)
    if not asm.run():
        raise AssertionError(f'어셈블 실패: {asm.errors}')
    b = asm.binary()
    return asm, [int.from_bytes(b[i:i + 4], 'little') for i in range(0, len(b), 4)]


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def pdf_p19_listing():
    """19쪽 prog.lst 예시: 주소 · 기계어 열 전체."""
    src = '''
        .equ    LEDR, 0xFF200000
        .globl  _start
        .text
_start: li      sp, _stack_top
        li      t0, LEDR
        la      t1, count
loop:   lw      t2, 0(t1)
        addi    t2, t2, 1
        sw      t2, 0(t1)
        sw      t2, 0(t0)
        j       loop
        .data
count:  .word   0
'''
    asm, w = words(src)
    expect = [0x00040137, 0x00010113, 0xFF2002B7, 0x00028293, 0x00000317, 0x02030313,
              0x00032383, 0x00138393, 0x00732023, 0x0072A023, 0xFF1FF06F, 0x00000000,
              0x00000000]
    assert w == expect, [f'{x:08X}' for x in w]
    assert asm.resolve('count') == 0x00010030
    assert asm.resolve('loop') == 0x00010018


@case
def pdf_p8_store_branch():
    """8쪽: sw t0, 8(sp) -> 0x00512423,  beq a0, a1, +8 -> 0x00B50463."""
    _, w = words('''
        sw   t0, 8(sp)
here:   beq  a0, a1, target
        nop
target: nop
''')
    assert w[0] == 0x00512423, f'{w[0]:08X}'
    assert w[1] == 0x00B50463, f'{w[1]:08X}'


@case
def pdf_p12_li():
    """12쪽: li t0, 0x12345FFF -> lui t0, 0x12346 ; addi t0, t0, -1."""
    _, w = words('li t0, 0x12345FFF\n')
    lui = 0x12346 << 12 | 5 << 7 | 0b0110111
    addi = (-1 & 0xFFF) << 20 | 5 << 15 | 5 << 7 | 0b0010011
    assert w == [lui, addi], [f'{x:08X}' for x in w]


@case
def pdf_p12_la():
    """12쪽: PC=0x10008 에서 symbol=0x10400 -> auipc t0, 0 ; addi t0, t0, 0x3F8."""
    src = 'nop\nnop\nla t0, sym\n' + 'nop\n' * ((0x10400 - 0x10010) // 4) + 'sym: nop\n'
    _, w = words(src)
    assert w[2] == 0x00000297, f'{w[2]:08X}'                      # auipc t0, 0
    assert w[3] == (0x3F8 << 20 | 5 << 15 | 5 << 7 | 0x13), f'{w[3]:08X}'


@case
def pdf_p11_fixed():
    """11 · 9 · 10쪽 고정 인코딩: nop · ecall · ebreak · fence · mret · wfi."""
    _, w = words('nop\necall\nebreak\nfence\nmret\nwfi\n')
    assert w == [0x00000013, 0x00000073, 0x00100073, 0x0FF0000F, 0x30200073, 0x10500073]


@case
def pdf_p9_lui():
    """9쪽: lui t0, 0xFF200 -> t0 = 0xFF200000."""
    _, w = words('lui t0, 0xFF200\nauipc t1, 0\n')
    assert w == [0xFF2002B7, 0x00000317], [f'{x:08X}' for x in w]


@case
def pdf_p16_data():
    """16쪽: .byte/.half/.asciz 가 리틀엔디안으로, 정렬 없이 이어 놓인다."""
    asm, _ = words('''
        .data
table:  .word  task_a, task_b, task_c
ntask:  .word  3
flags:  .byte  1, 0, 1
period: .half  100, 250
name:   .asciz "rtos"
        .text
task_a: nop
task_b: nop
task_c: nop
''')
    d = asm.image['data']
    assert d[12:16] == bytes([3, 0, 0, 0])
    assert d[16:19] == bytes([1, 0, 1])
    assert d[19:23] == bytes([0x64, 0, 0xFA, 0])
    assert d[23:28] == b'rtos\0'
    assert d[0:4] == (0x10000).to_bytes(4, 'little')
    assert d[8:12] == (0x10008).to_bytes(4, 'little')


@case
def pdf_p3_symbols():
    """3쪽: 미리 정의된 심볼 5개와 16바이트 정렬."""
    asm, _ = words('''
        nop
        .data
        .byte 1, 2, 3
        .bss
        .space 100
        .text
        nop
        nop
''')
    assert asm.resolve('TEXT_START') == 0x10000
    assert asm.resolve('_data_start') == 0x10010     # text 12 B -> 16 으로 올림
    assert asm.resolve('_bss_start') == 0x10020      # data 3 B -> 16 으로 올림
    assert asm.resolve('_bss_end') == 0x10020 + 100
    assert asm.resolve('_stack_top') == 0x40000
    assert len(asm.binary()) == 0x13                 # bss 는 파일에 없음


@case
def pdf_p21_example():
    """21쪽 예제: 오류 없이 어셈블되고, show 전방 참조 · count 배치가 맞다 (PDF 에 기계어 값은 없음)."""
    asm, w = words('''
        .equ    LEDR, 0xFF200000
        .equ    SW,   0xFF200040
        .globl  _start
        .text
_start: li      sp, _stack_top
        li      s0, SW
        li      s1, LEDR
        la      s2, count
main:   lw      a0, 0(s0)
        call    show
        lw      t0, 0(s2)
        addi    t0, t0, 1
        sw      t0, 0(s2)
        j       main
show:   sw      a0, 0(s1)
        ret
        .data
count:  .word   0
''')
    assert asm.resolve('show') == 0x10038             # li 3개(24 B) + la(8 B) + 명령 6개
    assert asm.resolve('count') == 0x10040            # text 0x40 B, 이미 16 정렬
    off = 0x10038 - 0x10024                           # call show 의 PC 상대 오프셋
    jal = ((off >> 1) & 0x3FF) << 21 | 1 << 7 | 0b1101111
    assert w[9] == jal, f'{w[9]:08X}'


@case
def jal_label_is_ra():
    """교수 공지(PDF 11쪽 정정): jal label == jal ra, label."""
    _, w = words('jal f\nf: jal ra, f\n')
    assert w[0] == 0x004000EF, f'{w[0]:08X}'         # jal ra, +4


def main():
    failed = 0
    for fn in CASES:
        try:
            fn()
            print(f'PASS  {fn.__name__}')
        except AssertionError as e:
            failed += 1
            print(f'FAIL  {fn.__name__}: {e}')
    print(f'{len(CASES) - failed}/{len(CASES)} 통과')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
