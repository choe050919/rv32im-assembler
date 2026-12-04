# 인코딩 대조용: CPU 명령 56개와 가상 명령을 한 번씩 쓴다.
# 실행하는 프로그램이 아니다. CPUlator 에서 같은 소스를 Compile 한 Disassembly 와
# rvasm 이 만든 all_insns.lst 의 기계어를 줄마다 맞춰 본다.
# 레지스터와 즉시값은 비트 배치가 드러나도록 서로 다른 값을 고른다 (음수 · 경계값 포함).

        .equ    NEG, -2048
        .globl  _start
        .text
_start:
# ---- R-type: RV32I 10 ---------------------------------------------------
        add     x1, x2, x3
        sub     x4, x5, x6
        sll     x7, x8, x9
        slt     x10, x11, x12
        sltu    x13, x14, x15
        xor     x16, x17, x18
        srl     x19, x20, x21
        sra     x22, x23, x24
        or      x25, x26, x27
        and     x28, x29, x30
# ---- R-type: M 8 --------------------------------------------------------
        mul     s1, s1, t2
        mulh    a0, a1, a2
        mulhsu  a3, a4, a5
        mulhu   a6, a7, s2
        div     s3, s4, s5
        divu    s6, s7, s8
        rem     s9, s10, s11
        remu    t3, t4, t5
# ---- I-type: 즉시값 연산 9 ---------------------------------------------------
        addi    sp, sp, -16
        slti    t0, t1, 2047
        sltiu   t0, t1, NEG
        xori    a0, a1, -1
        ori     a0, a1, 0x7FF
        andi    a0, a1, 0x0F0
        slli    t6, t6, 31
        srli    t6, t6, 1
        srai    t6, t6, 17
# ---- I-type: 로드 5 · jalr --------------------------------------------------
        lb      a0, -1(sp)
        lh      a0, 2(sp)
        lw      ra, 12(sp)
        lbu     t0, 0(a0)
        lhu     t0, 2046(a0)
        lw      t0, (a0)
        jalr    x0, 0(ra)
        jalr    ra, -4(t1)
# ---- S-type 3 -------------------------------------------------------------
        sb      t0, -1(sp)
        sh      t0, 1023(sp)
        sw      t0, 8(sp)
        sw      t6, -2048(s11)
# ---- B-type 6 (앞으로 · 뒤로) ----------------------------------------------------
back:   beq     a0, a1, fwd
        bne     a0, a1, back
        blt     t0, t1, fwd
        bge     t0, t1, back
        bltu    s0, s1, fwd
        bgeu    s0, s1, back
fwd:
# ---- U-type 2 · J-type 1 ---------------------------------------------------
        lui     t0, 0xFF200
        lui     t1, 0
        auipc   t1, 0
        auipc   t2, 0xFFFFF
        jal     ra, back
        jal     x0, far
# ---- 시스템 3 ----------------------------------------------------------------
        ecall
        ebreak
        fence
# ---- CSR 6 · mret · wfi --------------------------------------------------------
        csrrw   t0, mtvec, t1
        csrrs   t0, mstatus, x0
        csrrc   x0, mie, t2
        csrrwi  x0, mscratch, 31
        csrrsi  x0, mstatus, 8
        csrrci  a0, mip, 1
        csrrs   t0, mhartid, x0
        csrrs   t0, mepc, x0
        csrrs   t0, mcause, x0
        csrrs   t0, mtval, x0
        csrrw   x0, 0x7C0, t0
        mret
        wfi
# ---- 가상 명령 ---------------------------------------------------------------
        li      a0, 2047
        li      a0, -2048
        li      a0, 2048
        li      a0, 0x12345FFF
        li      a0, 0x80000010
        li      a0, -1
        li      a0, 'A'
        li      a0, (1 << 16) | (1 << 18)
        li      a0, -'a' + 10
        li      sp, _stack_top
        la      a0, msg
        mv      a0, a1
        nop
        not     a0, a1
        neg     a0, a1
        j       fwd
        jr      t0
        jal     back
        call    back
        ret
        beqz    a0, fwd
        bnez    a0, fwd
        bgt     a0, a1, fwd
        ble     a0, a1, fwd
        bgtu    a0, a1, fwd
        bleu    a0, a1, fwd
        bltz    a0, fwd
        bgtz    a0, fwd
        csrr    t0, mcause
        csrw    mtvec, t0
        csrs    mie, t0
        csrsi   mstatus, 8
        csrci   mstatus, 8
        .space  2000
far:    nop

        .data
msg:    .asciz  "hi\n"
        .align  2
tbl:    .word   _start, far, -1
        .half   0x1234
        .byte   'A', -1
