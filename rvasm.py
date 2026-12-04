#!/usr/bin/env python3
"""최소 기능 RV32IM 어셈블러.

사용법:  python rvasm.py prog.s [-o prog.bin] [--no-lst]

prog.s 를 읽어 prog.bin(text ‖ 패딩 ‖ data 의 raw 이미지, 0x00010000 적재용)과
prog.lst(주소 · 기계어 · 소스 리스팅과 심볼 테이블)를 만든다.
오류가 하나라도 있으면 어떤 파일도 만들지 않고 종료 코드 1 로 끝난다.
"""
import argparse
import os
import re
import sys

TEXT_START = 0x00010000
STACK_TOP = 0x00040000
SECTION_ALIGN = 16

SECTIONS = ('text', 'data', 'bss')
SECTION_LETTER = {'text': 'T', 'data': 'D', 'bss': 'B'}


class AsmError(Exception):
    pass


class NotConstant(Exception):
    """pass 1 에서 아직 값을 정할 수 없는 심볼(라벨 주소 등)을 만났다."""


# ---------------------------------------------------------------------------
# 레지스터 · CSR 이름
# ---------------------------------------------------------------------------
REGS = {f'x{i}': i for i in range(32)}
for _i, _n in enumerate(['zero', 'ra', 'sp', 'gp', 'tp', 't0', 't1', 't2', 's0', 's1',
                         'a0', 'a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'a7',
                         's2', 's3', 's4', 's5', 's6', 's7', 's8', 's9', 's10', 's11',
                         't3', 't4', 't5', 't6']):
    REGS[_n] = _i
REGS['fp'] = 8

CSRS = {
    'mstatus': 0x300, 'mie': 0x304, 'mtvec': 0x305, 'mscratch': 0x340, 'mepc': 0x341,
    'mcause': 0x342, 'mtval': 0x343, 'mip': 0x344, 'mhartid': 0xF14,
}

# ---------------------------------------------------------------------------
# 실제 명령 표
# ---------------------------------------------------------------------------
OP_R = {  # 이름: (funct7, funct3)
    'add': (0x00, 0), 'sub': (0x20, 0), 'sll': (0x00, 1), 'slt': (0x00, 2),
    'sltu': (0x00, 3), 'xor': (0x00, 4), 'srl': (0x00, 5), 'sra': (0x20, 5),
    'or': (0x00, 6), 'and': (0x00, 7),
    'mul': (0x01, 0), 'mulh': (0x01, 1), 'mulhsu': (0x01, 2), 'mulhu': (0x01, 3),
    'div': (0x01, 4), 'divu': (0x01, 5), 'rem': (0x01, 6), 'remu': (0x01, 7),
}
OP_IMM = {'addi': 0, 'slti': 2, 'sltiu': 3, 'xori': 4, 'ori': 6, 'andi': 7}
OP_SHIFT = {'slli': (0x00, 1), 'srli': (0x00, 5), 'srai': (0x20, 5)}
OP_LOAD = {'lb': 0, 'lh': 1, 'lw': 2, 'lbu': 4, 'lhu': 5}
OP_STORE = {'sb': 0, 'sh': 1, 'sw': 2}
OP_BRANCH = {'beq': 0, 'bne': 1, 'blt': 4, 'bge': 5, 'bltu': 6, 'bgeu': 7}
OP_CSR = {'csrrw': 1, 'csrrs': 2, 'csrrc': 3}
OP_CSRI = {'csrrwi': 5, 'csrrsi': 6, 'csrrci': 7}
OP_FIXED = {
    'ecall': 0x00000073, 'ebreak': 0x00100073, 'fence': 0x0FF0000F,
    'mret': 0x30200073, 'wfi': 0x10500073,
}
REAL_INSNS = (set(OP_R) | set(OP_IMM) | set(OP_SHIFT) | set(OP_LOAD) | set(OP_STORE)
              | set(OP_BRANCH) | set(OP_CSR) | set(OP_CSRI) | set(OP_FIXED)
              | {'lui', 'auipc', 'jal', 'jalr'})

# 단순 치환 가상 명령: 이름 -> (피연산자 수, 치환 함수)
SIMPLE_PSEUDO = {
    'mv':    (2, lambda o: [('addi', [o[0], o[1], '0'])]),
    'nop':   (0, lambda o: [('addi', ['x0', 'x0', '0'])]),
    'not':   (2, lambda o: [('xori', [o[0], o[1], '-1'])]),
    'neg':   (2, lambda o: [('sub', [o[0], 'x0', o[1]])]),
    'seqz':  (2, lambda o: [('sltiu', [o[0], o[1], '1'])]),
    'snez':  (2, lambda o: [('sltu', [o[0], 'x0', o[1]])]),
    'sltz':  (2, lambda o: [('slt', [o[0], o[1], 'x0'])]),
    'sgtz':  (2, lambda o: [('slt', [o[0], 'x0', o[1]])]),
    'j':     (1, lambda o: [('jal', ['x0', o[0]])]),
    'jr':    (1, lambda o: [('jalr', ['x0', '0(' + o[0] + ')'])]),
    'call':  (1, lambda o: [('jal', ['ra', o[0]])]),
    'ret':   (0, lambda o: [('jalr', ['x0', '0(ra)'])]),
    'beqz':  (2, lambda o: [('beq', [o[0], 'x0', o[1]])]),
    'bnez':  (2, lambda o: [('bne', [o[0], 'x0', o[1]])]),
    'blez':  (2, lambda o: [('bge', ['x0', o[0], o[1]])]),
    'bgez':  (2, lambda o: [('bge', [o[0], 'x0', o[1]])]),
    'bltz':  (2, lambda o: [('blt', [o[0], 'x0', o[1]])]),
    'bgtz':  (2, lambda o: [('blt', ['x0', o[0], o[1]])]),
    'bgt':   (3, lambda o: [('blt', [o[1], o[0], o[2]])]),
    'ble':   (3, lambda o: [('bge', [o[1], o[0], o[2]])]),
    'bgtu':  (3, lambda o: [('bltu', [o[1], o[0], o[2]])]),
    'bleu':  (3, lambda o: [('bgeu', [o[1], o[0], o[2]])]),
    'csrr':  (2, lambda o: [('csrrs', [o[0], o[1], 'x0'])]),
    'csrw':  (2, lambda o: [('csrrw', ['x0', o[0], o[1]])]),
    'csrs':  (2, lambda o: [('csrrs', ['x0', o[0], o[1]])]),
    'csrc':  (2, lambda o: [('csrrc', ['x0', o[0], o[1]])]),
    'csrwi': (2, lambda o: [('csrrwi', ['x0', o[0], o[1]])]),
    'csrsi': (2, lambda o: [('csrrsi', ['x0', o[0], o[1]])]),
    'csrci': (2, lambda o: [('csrrci', ['x0', o[0], o[1]])]),
}
PSEUDO_INSNS = set(SIMPLE_PSEUDO) | {'li', 'la'}

DIRECTIVES = {'.text', '.data', '.bss', '.globl', '.global', '.equ', '.byte', '.half',
              '.word', '.ascii', '.asciz', '.space', '.align'}


# ---------------------------------------------------------------------------
# 문자열 · 문자 상수
# ---------------------------------------------------------------------------
ESCAPES = {'n': 10, 't': 9, 'r': 13, '0': 0, '\\': 92, '"': 34, "'": 39, 'a': 7, 'b': 8,
           'f': 12, 'v': 11}


def decode_escaped(body):
    """따옴표 안쪽 문자열을 바이트열로 바꾼다 (\\n \\t \\0 \\\\ \\" \\xHH 등)."""
    out = bytearray()
    i = 0
    while i < len(body):
        c = body[i]
        if c != '\\':
            out += c.encode('utf-8')
            i += 1
            continue
        if i + 1 >= len(body):
            raise AsmError('문자열이 역슬래시로 끝남')
        e = body[i + 1]
        if e == 'x':
            m = re.match(r'[0-9A-Fa-f]{1,2}', body[i + 2:])
            if not m:
                raise AsmError('잘못된 \\x 이스케이프')
            out.append(int(m.group(0), 16))
            i += 2 + len(m.group(0))
        elif e in ESCAPES:
            out.append(ESCAPES[e])
            i += 2
        else:
            raise AsmError(f'알 수 없는 이스케이프 \\{e}')
    return bytes(out)


def parse_string(tok):
    tok = tok.strip()
    if len(tok) < 2 or tok[0] != '"' or tok[-1] != '"':
        raise AsmError(f'문자열이 아님: {tok}')
    return decode_escaped(tok[1:-1])


# ---------------------------------------------------------------------------
# 줄 나누기
# ---------------------------------------------------------------------------
def strip_comment(line):
    """# 부터 줄 끝까지 지운다. 문자열 · 문자 상수 안의 # 는 그대로 둔다."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == '\\':
                i += 2
                continue
            if c == quote:
                quote = None
        elif c == '#':
            return line[:i]
        elif c in '"\'':
            quote = c
        i += 1
    return line


def split_operands(s):
    """쉼표로 피연산자를 나눈다. 괄호 · 따옴표 안의 쉼표는 나누지 않는다."""
    s = s.strip()
    if not s:
        return []
    parts, cur, depth, quote = [], [], 0, None
    i = 0
    while i < len(s):
        c = s[i]
        if quote:
            cur.append(c)
            if c == '\\' and i + 1 < len(s):
                cur.append(s[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in '"\'':
            quote = c
            cur.append(c)
        elif c == '(':
            depth += 1
            cur.append(c)
        elif c == ')':
            depth -= 1
            cur.append(c)
        elif c == ',' and depth == 0:
            parts.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append(''.join(cur).strip())
    if any(p == '' for p in parts):
        raise AsmError('빈 피연산자 (쉼표 확인)')
    return parts


LABEL_RE = re.compile(r'\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*:')
SYMBOL_RE = re.compile(r'[A-Za-z_.][A-Za-z0-9_.]*$')


# ---------------------------------------------------------------------------
# 수식 계산 (GNU as 와 같은 우선순위)
#   높음: 단항 - ~ +  >  * / % << >>  >  | & ^  >  + -   : 낮음
# ---------------------------------------------------------------------------
TOKEN_RE = re.compile(r"""
    \s*(?:
      (?P<num>0[xX][0-9A-Fa-f_]+|0[bB][01_]+|[0-9][0-9_]*)
    | (?P<chr>'(?:\\x[0-9A-Fa-f]{1,2}|\\.|[^\\'])')
    | (?P<sym>[A-Za-z_.][A-Za-z0-9_.]*)
    | (?P<op><<|>>|[-+*/%|&^~()])
    )""", re.VERBOSE)


def tokenize(expr):
    toks, pos = [], 0
    expr = expr.rstrip()
    while pos < len(expr):
        m = TOKEN_RE.match(expr, pos)
        if not m or m.end() == pos:
            raise AsmError(f'수식을 읽을 수 없음: {expr!r}')
        pos = m.end()
        if m.group('num'):
            t = m.group('num').replace('_', '')
            if t[:2] in ('0x', '0X'):
                toks.append(('n', int(t[2:], 16)))
            elif t[:2] in ('0b', '0B'):
                toks.append(('n', int(t[2:], 2)))
            else:
                toks.append(('n', int(t, 10)))
        elif m.group('chr'):
            b = decode_escaped(m.group('chr')[1:-1])
            if len(b) != 1:
                raise AsmError(f'문자 상수는 한 바이트여야 함: {m.group("chr")}')
            toks.append(('n', b[0]))
        elif m.group('sym'):
            toks.append(('s', m.group('sym')))
        else:
            toks.append(('o', m.group('op')))
    return toks


class ExprParser:
    def __init__(self, toks, resolve):
        self.toks, self.i, self.resolve = toks, 0, resolve

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take_op(self, ops):
        k, v = self.peek()
        if k == 'o' and v in ops:
            self.i += 1
            return v
        return None

    def parse(self):
        if not self.toks:
            raise AsmError('빈 수식')
        v = self.add()
        if self.i != len(self.toks):
            raise AsmError(f'수식 끝에 남은 토큰: {self.toks[self.i][1]}')
        return v

    def add(self):
        v = self.bit()
        while True:
            op = self.take_op(('+', '-'))
            if op is None:
                return v
            r = self.bit()
            v = v + r if op == '+' else v - r

    def bit(self):
        v = self.mul()
        while True:
            op = self.take_op(('|', '&', '^'))
            if op is None:
                return v
            r = self.mul()
            v = v | r if op == '|' else (v & r if op == '&' else v ^ r)

    def mul(self):
        v = self.unary()
        while True:
            op = self.take_op(('*', '/', '%', '<<', '>>'))
            if op is None:
                return v
            r = self.unary()
            if op == '*':
                v = v * r
            elif op in ('/', '%'):
                if r == 0:
                    raise AsmError('0 으로 나눔')
                q = abs(v) // abs(r) * (1 if (v >= 0) == (r >= 0) else -1)   # 0 방향 절사
                v = q if op == '/' else v - q * r
            elif op == '<<':
                v = v << r
            else:
                v = v >> r

    def unary(self):
        op = self.take_op(('-', '~', '+'))
        if op == '-':
            return -self.unary()
        if op == '~':
            return ~self.unary()
        if op == '+':
            return self.unary()
        return self.primary()

    def primary(self):
        k, v = self.peek()
        if k is None:
            raise AsmError('수식이 중간에 끝남')
        self.i += 1
        if k == 'n':
            return v
        if k == 's':
            return self.resolve(v)
        if v == '(':
            r = self.add()
            if self.take_op((')',)) is None:
                raise AsmError('닫는 괄호 없음')
            return r
        raise AsmError(f'수식에 올 수 없는 기호: {v}')


def to_signed32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


def hi_lo(v):
    """32비트 값 v 를 lui/auipc 의 상위 20비트와 addi 의 하위 12비트(부호 있음)로 나눈다."""
    v = to_signed32(v)
    hi = (v + 0x800) >> 12
    lo = v - (hi << 12)
    return hi & 0xFFFFF, lo


# ---------------------------------------------------------------------------
# 어셈블러
# ---------------------------------------------------------------------------
class Stmt:
    """한 줄에서 나온 명령 또는 지시어 하나."""

    def __init__(self, lineno, section, offset, kind, name, ops):
        self.lineno, self.section, self.offset = lineno, section, offset
        self.kind, self.name, self.ops = kind, name, ops
        self.size = 0
        self.payload = None     # .ascii/.asciz 바이트, li 의 2명령 여부 등


class Assembler:
    def __init__(self, src_name, text):
        self.src_name = src_name
        self.lines = text.splitlines()
        self.errors = []
        self.warnings = []
        self.labels = {}        # 이름 -> (영역, 오프셋, 줄)
        self.equs = {}          # 이름 -> (수식, 줄)
        self.equ_cache = {}
        self.equ_busy = set()
        self.globals = {}       # 이름 -> 줄
        self.stmts = []
        self.line_labels = {}   # 줄 -> [라벨]
        self.size = {s: 0 for s in SECTIONS}
        self.max_align = {s: SECTION_ALIGN for s in SECTIONS}
        self.base = {}
        self.final = False      # pass 2 에서 True: 라벨 주소를 값으로 쓸 수 있음

    # ---- 오류 ----------------------------------------------------------------
    def err(self, lineno, msg):
        self.errors.append((lineno, msg))

    def warn(self, lineno, msg):
        self.warnings.append((lineno, msg))

    # ---- 심볼 ----------------------------------------------------------------
    def resolve(self, name):
        if name in self.equs:
            if name in self.equ_cache:
                return self.equ_cache[name]
            if name in self.equ_busy:
                raise AsmError(f'.equ {name} 가 자기 자신을 참조함')
            self.equ_busy.add(name)
            try:
                v = self.eval(self.equs[name][0])
            finally:
                self.equ_busy.discard(name)
            if self.final:
                self.equ_cache[name] = v
            return v
        if name == 'TEXT_START':
            return TEXT_START
        if name == '_stack_top':
            return STACK_TOP
        if name in self.labels:
            if not self.final:
                raise NotConstant(name)
            sec, off, _ = self.labels[name]
            return self.base[sec] + off
        if name in ('_data_start', '_bss_start', '_bss_end'):
            if not self.final:
                raise NotConstant(name)
            return {'_data_start': self.base['data'], '_bss_start': self.base['bss'],
                    '_bss_end': self.base['bss'] + self.size['bss']}[name]
        if not self.final:
            raise NotConstant(name)     # 뒤에 나올 라벨일 수 있다
        raise AsmError(f'정의되지 않은 심볼: {name}')

    def eval(self, expr):
        return ExprParser(tokenize(expr), self.resolve).parse()

    def eval_const(self, expr, what):
        """pass 1 에서 값이 정해져야 하는 수식 (.space · .align 크기 등)."""
        try:
            return self.eval(expr)
        except NotConstant as e:
            raise AsmError(f'{what} 에는 상수만 쓸 수 있음 (라벨 {e} 사용)')

    def define_label(self, lineno, name, section, offset):
        if name in self.labels:
            self.err(lineno, f'중복 라벨: {name} (처음 정의: {self.labels[name][2]}행)')
        elif name in self.equs:
            self.err(lineno, f'{name} 는 이미 .equ 로 정의됨')
        elif name in ('TEXT_START', '_data_start', '_bss_start', '_bss_end', '_stack_top'):
            self.err(lineno, f'{name} 는 미리 정의된 심볼이라 다시 정의할 수 없음')
        else:
            self.labels[name] = (section, offset, lineno)

    # ---- pass 1 --------------------------------------------------------------
    def pass1(self):
        section = 'text'
        for lineno, raw in enumerate(self.lines, 1):
            line = strip_comment(raw)
            try:
                # 라벨들
                while True:
                    m = LABEL_RE.match(line)
                    if not m:
                        break
                    self.define_label(lineno, m.group(1), section, self.size[section])
                    self.line_labels.setdefault(lineno, []).append(m.group(1))
                    line = line[m.end():]
                line = line.strip()
                if not line:
                    continue
                parts = line.split(None, 1)
                name = parts[0]
                ops = split_operands(parts[1]) if len(parts) > 1 else []
                if name.startswith('.'):
                    section = self.directive_pass1(lineno, section, name.lower(), ops)
                else:
                    self.insn_pass1(lineno, section, name.lower(), ops)
            except AsmError as e:
                self.err(lineno, str(e))

    def add_stmt(self, st, size):
        st.size = size
        self.stmts.append(st)
        self.size[st.section] += size

    def directive_pass1(self, lineno, section, name, ops):
        if name not in DIRECTIVES:
            raise AsmError(f'지원하지 않는 지시어: {name}')
        if name in ('.text', '.data', '.bss'):
            if ops:
                raise AsmError(f'{name} 에는 피연산자가 없음')
            return name[1:]
        if name in ('.globl', '.global'):
            if not ops:
                raise AsmError(f'{name} 에 심볼 이름이 필요함')
            for o in ops:
                if not SYMBOL_RE.match(o):
                    raise AsmError(f'잘못된 심볼 이름: {o}')
                self.globals.setdefault(o, lineno)
            return section
        if name == '.equ':
            if len(ops) != 2:
                raise AsmError('.equ NAME, value 형식이어야 함')
            sym = ops[0]
            if not SYMBOL_RE.match(sym):
                raise AsmError(f'잘못된 심볼 이름: {sym}')
            if sym in self.equs:
                raise AsmError(f'.equ {sym} 재정의 불가 (처음 정의: {self.equs[sym][1]}행)')
            if sym in self.labels or sym in ('TEXT_START', '_data_start', '_bss_start',
                                             '_bss_end', '_stack_top'):
                raise AsmError(f'{sym} 는 이미 정의된 심볼임')
            tokenize(ops[1])        # 문법 오류는 여기서 바로 알린다
            self.equs[sym] = (ops[1], lineno)
            return section

        off = self.size[section]
        st = Stmt(lineno, section, off, 'data', name, ops)
        if section == 'bss' and name not in ('.space', '.align'):
            raise AsmError(f'.bss 에는 값을 넣는 지시어({name})를 쓸 수 없음 (.space · .align 만 허용)')
        if name == '.align':
            if len(ops) != 1:
                raise AsmError('.align k 형식이어야 함')
            k = self.eval_const(ops[0], '.align')
            if not 0 <= k <= 16:
                raise AsmError(f'.align 값 범위(0~16) 밖: {k}')
            a = 1 << k
            self.max_align[section] = max(self.max_align[section], a)
            self.add_stmt(st, (a - off % a) % a)
        elif name == '.space':
            if len(ops) not in (1, 2):
                raise AsmError('.space n [, fill] 형식이어야 함')
            n = self.eval_const(ops[0], '.space')
            if n < 0:
                raise AsmError(f'.space 크기가 음수: {n}')
            if len(ops) == 2 and section == 'bss':
                raise AsmError('.bss 의 .space 에는 채울 값을 줄 수 없음')
            self.add_stmt(st, n)
        elif name in ('.byte', '.half', '.word'):
            if not ops:
                raise AsmError(f'{name} 에 값이 하나 이상 필요함')
            for o in ops:
                tokenize(o)
            self.add_stmt(st, len(ops) * {'.byte': 1, '.half': 2, '.word': 4}[name])
        elif name in ('.ascii', '.asciz'):
            if not ops:
                raise AsmError(f'{name} 에 문자열이 필요함')
            b = b''.join(parse_string(o) + (b'\0' if name == '.asciz' else b'') for o in ops)
            st.payload = b
            self.add_stmt(st, len(b))
        return section

    def insn_pass1(self, lineno, section, name, ops):
        if name not in REAL_INSNS and name not in PSEUDO_INSNS:
            raise AsmError(f'알 수 없는 명령: {name}')
        if section == 'bss':
            raise AsmError('.bss 에는 명령을 둘 수 없음')
        off = self.size[section]
        if off % 4:
            raise AsmError(f'명령 위치가 4의 배수가 아님 (영역 오프셋 0x{off:X}). .align 2 를 넣을 것')
        st = Stmt(lineno, section, off, 'insn', name, ops)
        size = 4
        if name == 'la':
            size = 8
        elif name == 'li':
            if len(ops) != 2:
                raise AsmError('li rd, imm 형식이어야 함')
            try:
                v = self.eval(ops[1])
                size = 4 if -2048 <= v <= 2047 else 8
            except NotConstant:
                size = 8        # 라벨 주소 등은 pass 1 에서 모르므로 항상 lui+addi
            st.payload = size
        self.add_stmt(st, size)

    # ---- 배치 ----------------------------------------------------------------
    def layout(self):
        def up(x, a):
            return (x + a - 1) // a * a
        self.base['text'] = TEXT_START
        self.base['data'] = up(TEXT_START + self.size['text'], self.max_align['data'])
        self.base['bss'] = up(self.base['data'] + self.size['data'], self.max_align['bss'])

    # ---- pass 2 --------------------------------------------------------------
    def pass2(self):
        self.final = True
        self.image = {s: bytearray(self.size[s]) for s in ('text', 'data')}
        self.listing = {}       # 줄 -> [(주소, 표시 문자열, 확장 문자열)]
        for st in self.stmts:
            addr = self.base[st.section] + st.offset
            try:
                if st.kind == 'insn':
                    words = self.encode_stmt(st, addr)
                    if 4 * len(words) != st.size:
                        raise AsmError('내부 오류: pass 1 과 pass 2 의 크기가 다름')
                    for k, (w, txt) in enumerate(words):
                        self.image[st.section][st.offset + 4 * k: st.offset + 4 * k + 4] = \
                            w.to_bytes(4, 'little')
                        self.listing.setdefault(st.lineno, []).append(
                            (addr + 4 * k, f'{w:08X}', txt))
                else:
                    data = self.data_bytes(st, addr)
                    if st.section != 'bss':
                        self.image[st.section][st.offset: st.offset + len(data)] = data
                        for k in range(0, len(data), 4):
                            chunk = ' '.join(f'{b:02X}' for b in data[k:k + 4])
                            self.listing.setdefault(st.lineno, []).append((addr + k, chunk, None))
                    elif st.size:
                        self.listing.setdefault(st.lineno, []).append(
                            (addr, f'(bss {st.size} B)', None))
            except AsmError as e:
                self.err(st.lineno, str(e))
        for g, ln in self.globals.items():
            if g not in self.labels and g not in self.equs:
                self.warn(ln, f'.globl 로 표시한 {g} 가 정의되지 않음')
        if '_start' in self.labels:
            sec, off, ln = self.labels['_start']
            if sec != 'text' or off != 0:
                self.warn(ln, f'_start 가 0x{TEXT_START:08X} 에 있지 않음 (CPU 는 text 첫 명령부터 실행)')

    def data_bytes(self, st, addr):
        n = st.name
        if n == '.align':
            return bytes(st.size)
        if n == '.space':
            fill = 0
            if len(st.ops) == 2:
                fill = self.eval(st.ops[1])
                if not -128 <= fill <= 255:
                    raise AsmError(f'.space 채움 값 범위(-128~255) 밖: {fill}')
            return bytes([fill & 0xFF]) * st.size
        if n in ('.ascii', '.asciz'):
            return st.payload
        width = {'.byte': 1, '.half': 2, '.word': 4}[n]
        lo, hi = {1: (-128, 255), 2: (-32768, 65535), 4: (-(1 << 31), (1 << 32) - 1)}[width]
        if width > 1 and addr % width:
            self.warn(st.lineno, f'{n} 가 {width}의 배수가 아닌 주소 0x{addr:08X} 에 놓임 (정렬 안 됨)')
        out = bytearray()
        for o in st.ops:
            v = self.eval(o)
            if not lo <= v <= hi:
                raise AsmError(f'{n} 값 범위({lo}~{hi}) 밖: {o} = {v}')
            out += (v & ((1 << (8 * width)) - 1)).to_bytes(width, 'little')
        return bytes(out)

    # ---- 피연산자 해석 ---------------------------------------------------------
    @staticmethod
    def reg(tok):
        r = REGS.get(tok.strip().lower())
        if r is None:
            raise AsmError(f'잘못된 레지스터: {tok}')
        return r

    def imm(self, tok, lo, hi, what='즉시값'):
        v = self.eval(tok)
        if not lo <= v <= hi:
            raise AsmError(f'{what} 범위({lo}~{hi}) 초과: {tok} = {v}')
        return v

    def mem(self, tok):
        """imm(rs1) 꼴. imm 을 생략하면 0."""
        m = re.match(r'^(.*)\(\s*([A-Za-z0-9]+)\s*\)\s*$', tok.strip())
        if not m:
            raise AsmError(f'메모리 피연산자는 imm(rs1) 형식이어야 함: {tok}')
        rs1 = self.reg(m.group(2))
        off = m.group(1).strip()
        imm = self.imm(off, -2048, 2047, '오프셋') if off else 0
        return imm, rs1

    def csr(self, tok):
        t = tok.strip()
        if t.lower() in CSRS:
            return CSRS[t.lower()]
        return self.imm(t, 0, 0xFFF, 'CSR 번호')

    @staticmethod
    def nops(name, ops, n):
        if len(ops) != n:
            raise AsmError(f'{name} 의 피연산자 개수가 틀림: {n}개 필요, {len(ops)}개 받음')

    # ---- 인코딩 ----------------------------------------------------------------
    def encode_stmt(self, st, pc):
        name, ops = st.name, st.ops
        if name == 'li':
            rd = self.reg(ops[0])
            v = self.eval(ops[1])
            if not -(1 << 31) <= v <= (1 << 32) - 1:
                raise AsmError(f'li 값이 32비트 범위를 넘음: {ops[1]} = {v}')
            if st.payload == 4:
                seq = [('addi', [ops[0], 'x0', str(v)])]
            else:
                hi, lo = hi_lo(v)
                seq = [('lui', [ops[0], f'0x{hi:X}']), ('addi', [ops[0], ops[0], str(lo)])]
            del rd
        elif name == 'la':
            self.nops(name, ops, 2)
            self.reg(ops[0])
            delta = self.eval(ops[1]) - pc
            hi, lo = hi_lo(delta)
            seq = [('auipc', [ops[0], f'0x{hi:X}']), ('addi', [ops[0], ops[0], str(lo)])]
        elif name == 'jal' and len(ops) == 1:
            seq = [('jal', ['ra', ops[0]])]
        elif name == 'jalr' and len(ops) == 1:
            seq = [('jalr', ['ra', '0(' + ops[0] + ')'])]
        elif name in SIMPLE_PSEUDO:
            n, f = SIMPLE_PSEUDO[name]
            self.nops(name, ops, n)
            seq = f(ops)
        else:
            return [(self.encode_real(name, ops, pc), None)]
        out = []
        for k, (rn, ro) in enumerate(seq):
            out.append((self.encode_real(rn, ro, pc + 4 * k), f'{rn} ' + ', '.join(ro)))
        return out

    def encode_real(self, name, ops, pc):
        if name in OP_R:
            self.nops(name, ops, 3)
            f7, f3 = OP_R[name]
            return (f7 << 25 | self.reg(ops[2]) << 20 | self.reg(ops[1]) << 15 | f3 << 12
                    | self.reg(ops[0]) << 7 | 0b0110011)
        if name in OP_IMM:
            self.nops(name, ops, 3)
            imm = self.imm(ops[2], -2048, 2047)
            return ((imm & 0xFFF) << 20 | self.reg(ops[1]) << 15 | OP_IMM[name] << 12
                    | self.reg(ops[0]) << 7 | 0b0010011)
        if name in OP_SHIFT:
            self.nops(name, ops, 3)
            f7, f3 = OP_SHIFT[name]
            sh = self.imm(ops[2], 0, 31, 'shamt')
            return (f7 << 25 | sh << 20 | self.reg(ops[1]) << 15 | f3 << 12
                    | self.reg(ops[0]) << 7 | 0b0010011)
        if name in OP_LOAD:
            self.nops(name, ops, 2)
            imm, rs1 = self.mem(ops[1])
            return ((imm & 0xFFF) << 20 | rs1 << 15 | OP_LOAD[name] << 12
                    | self.reg(ops[0]) << 7 | 0b0000011)
        if name == 'jalr':
            if len(ops) == 2:
                imm, rs1 = self.mem(ops[1])
            elif len(ops) == 3:
                rs1, imm = self.reg(ops[1]), self.imm(ops[2], -2048, 2047)
            else:
                raise AsmError('jalr rd, imm(rs1) 형식이어야 함')
            return (imm & 0xFFF) << 20 | rs1 << 15 | self.reg(ops[0]) << 7 | 0b1100111
        if name in OP_STORE:
            self.nops(name, ops, 2)
            imm, rs1 = self.mem(ops[1])
            imm &= 0xFFF
            return ((imm >> 5) << 25 | self.reg(ops[0]) << 20 | rs1 << 15 | OP_STORE[name] << 12
                    | (imm & 0x1F) << 7 | 0b0100011)
        if name in OP_BRANCH:
            self.nops(name, ops, 3)
            off = self.eval(ops[2]) - pc
            if off % 2:
                raise AsmError(f'분기 오프셋이 홀수: {off}')
            if not -4096 <= off <= 4094:
                raise AsmError(f'분기 거리(±4 KiB) 초과: {ops[2]} 까지 {off} 바이트')
            o = off & 0x1FFF
            return ((o >> 12) & 1) << 31 | ((o >> 5) & 0x3F) << 25 | self.reg(ops[1]) << 20 \
                | self.reg(ops[0]) << 15 | OP_BRANCH[name] << 12 | ((o >> 1) & 0xF) << 8 \
                | ((o >> 11) & 1) << 7 | 0b1100011
        if name in ('lui', 'auipc'):
            self.nops(name, ops, 2)
            imm = self.imm(ops[1], 0, 0xFFFFF, f'{name} 즉시값')
            return imm << 12 | self.reg(ops[0]) << 7 | (0b0110111 if name == 'lui' else 0b0010111)
        if name == 'jal':
            self.nops(name, ops, 2)
            off = self.eval(ops[1]) - pc
            if off % 2:
                raise AsmError(f'jal 오프셋이 홀수: {off}')
            if not -(1 << 20) <= off <= (1 << 20) - 2:
                raise AsmError(f'jal 거리(±1 MiB) 초과: {ops[1]} 까지 {off} 바이트')
            o = off & 0x1FFFFF
            return ((o >> 20) & 1) << 31 | ((o >> 1) & 0x3FF) << 21 | ((o >> 11) & 1) << 20 \
                | ((o >> 12) & 0xFF) << 12 | self.reg(ops[0]) << 7 | 0b1101111
        if name in OP_CSR:
            self.nops(name, ops, 3)
            return (self.csr(ops[1]) << 20 | self.reg(ops[2]) << 15 | OP_CSR[name] << 12
                    | self.reg(ops[0]) << 7 | 0b1110011)
        if name in OP_CSRI:
            self.nops(name, ops, 3)
            u = self.imm(ops[2], 0, 31, 'uimm5')
            return (self.csr(ops[1]) << 20 | u << 15 | OP_CSRI[name] << 12
                    | self.reg(ops[0]) << 7 | 0b1110011)
        if name in OP_FIXED:
            if ops:
                raise AsmError(f'{name} 에는 피연산자가 없음')
            return OP_FIXED[name]
        raise AsmError(f'알 수 없는 명령: {name}')

    # ---- 실행 · 출력 -------------------------------------------------------------
    def run(self):
        self.pass1()
        self.layout()
        self.pass2()
        return not self.errors

    def binary(self):
        out = bytearray(self.image['text'])
        if self.size['data']:
            out += bytes(self.base['data'] - TEXT_START - len(out))
            out += self.image['data']
        return bytes(out)

    def listing_text(self):
        rows = []
        text_end = TEXT_START + self.size['text']
        pad_done = False
        for lineno, raw in enumerate(self.lines, 1):
            src = raw.rstrip().expandtabs(8)
            entries = self.listing.get(lineno)
            if not pad_done and entries and entries[0][0] >= self.base['data'] \
                    and self.size['data'] and self.base['data'] > text_end:
                rows.append(f'{text_end:08X}  {"(패딩 " + str(self.base["data"] - text_end) + " B)":<12}')
                pad_done = True
            if not entries:
                addr = self.line_addr(lineno)
                rows.append(f'{addr:08X}  {"":12}  {src}' if addr is not None else f'{"":8}  {"":12}  {src}')
                continue
            for k, (addr, code, exp) in enumerate(entries):
                left = f'{addr:08X}  {code:<12}  '
                body = src if k == 0 else ''
                if exp:
                    body = f'{body:<56}  => {exp}'
                rows.append((left + body).rstrip())
        rows.append('')
        rows.append('SECTIONS')
        for s in SECTIONS:
            rows.append(f'  .{s:<5} {self.base[s]:08X} - {self.base[s] + self.size[s]:08X}  ({self.size[s]} B)')
        rows.append('')
        rows.append('SYMBOLS')
        for name, (sec, off, _) in sorted(self.labels.items(), key=lambda kv: self.base[kv[1][0]] + kv[1][1]):
            g = 'G' if name in self.globals else ''
            rows.append(f'  {name:<24} {self.base[sec] + off:08X} {SECTION_LETTER[sec]} {g}'.rstrip())
        for name in self.equs:
            try:
                v = f'{self.resolve(name) & 0xFFFFFFFF:08X}'
            except (AsmError, NotConstant):
                v = '????????'
            g = 'G' if name in self.globals else ''
            rows.append(f'  {name:<24} {v} = {g}'.rstrip())
        return '\n'.join(rows) + '\n'

    def line_addr(self, lineno):
        """명령 · 데이터가 없는 줄(라벨만 있는 줄 등)에 붙일 주소."""
        if lineno in self.line_labels:
            sec, off, _ = self.labels.get(self.line_labels[lineno][0], (None, None, None))
            if sec:
                return self.base[sec] + off
        return None


def read_source(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode('latin-1')


def main(argv=None):
    ap = argparse.ArgumentParser(description='최소 기능 RV32IM 어셈블러 (출력: raw binary, 0x00010000 적재)')
    ap.add_argument('source', help='입력 어셈블리 파일 (.s)')
    ap.add_argument('-o', '--output', help='출력 .bin 경로 (기본: 입력 이름.bin)')
    ap.add_argument('--no-lst', action='store_true', help='.lst 를 만들지 않음')
    args = ap.parse_args(argv)

    asm = Assembler(args.source, read_source(args.source))
    ok = asm.run()
    for ln, msg in sorted(asm.warnings):
        print(f'{args.source}:{ln}: 경고: {msg}', file=sys.stderr)
    for ln, msg in sorted(asm.errors):
        print(f'{args.source}:{ln}: 오류: {msg}', file=sys.stderr)
        print(f'    {asm.lines[ln - 1].strip()}', file=sys.stderr)
    if not ok:
        print(f'오류 {len(asm.errors)}개 — 출력 파일을 만들지 않음', file=sys.stderr)
        return 1

    stem = os.path.splitext(args.source)[0]
    bin_path = args.output or stem + '.bin'
    with open(bin_path, 'wb') as f:
        f.write(asm.binary())
    if not args.no_lst:
        with open(os.path.splitext(bin_path)[0] + '.lst', 'w', encoding='utf-8') as f:
            f.write(asm.listing_text())
    print(f'{bin_path}: {len(asm.binary())} B  (text {asm.size["text"]} B @ {asm.base["text"]:08X}, '
          f'data {asm.size["data"]} B @ {asm.base["data"]:08X}, bss {asm.size["bss"]} B @ {asm.base["bss"]:08X})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
