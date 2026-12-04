# RV32IM 최소 기능 어셈블러

시스템소프트웨어 과제. RISC-V 어셈블리 소스(`.s`)를 읽어 CPUlator `rv32-de10-lite` 의 `0x00010000` 에 그대로 올려 실행할 수 있는 raw 바이너리(`.bin`)와 리스팅(`.lst`)을 만든다. Python 3 표준 라이브러리만 쓴다.

AI(Claude)를 써서 만들었다. 쓴 프롬프트는 [docs/프롬프트.md](docs/프롬프트.md)에 있다.

## 사용법

```
python rvasm.py examples/asm_example1.s -o build/asm_example1.bin
```

- `build/asm_example1.bin`: text ‖ 0 패딩 ‖ data 의 raw 이미지. 파일 오프셋 = 주소 − `0x00010000`.
- `build/asm_example1.lst`: 주소 · 기계어 · 원본 소스. 가상 명령은 확장된 실제 명령을 `=>` 뒤에 보여 준다. 끝에 영역 범위와 심볼 테이블(T/D/B, `=` 는 `.equ`, `G` 는 `.globl`)이 붙는다.
- `-o` 를 생략하면 소스 옆에 `prog.bin`, `prog.lst` 를 만든다. `--no-lst` 로 리스팅을 끌 수 있다.
- 오류가 하나라도 있으면 줄 번호와 함께 모두 출력하고, 파일을 만들지 않으며 종료 코드 1 로 끝난다.

CPUlator 에서 실행: File → Load/Save Memory → Format `Raw`, Start address `10000` → Load from file 로 `.bin` 을 올리고, pc 를 `00010000` 으로 둔 뒤 Continue. 같은 페이지에서 먼저 편집기의 소스를 Compile 했다면 페이지를 새로 연 뒤 올린다. 그렇지 않으면 CPUlator 가 그 ELF 의 코드 영역 밖이라며 0x10000 에서 멈춘다.

## 저장소 구성

| 경로 | 내용 |
|---|---|
| `rvasm.py` | 어셈블러 본체 (two-pass) |
| `examples/asm_example1~4.s` | 교수님이 준 동작 확인 예제 4개 (스톱워치, 반응 속도 측정기, 공 튀기기, 명령 해석기). 고치지 않은 원본 |
| `tests/test_pdf.py` | 과제 PDF 에 적힌 기계어 값과 출력 대조 |
| `tests/test_errors.py` | PDF 20쪽의 반드시 잡아야 할 오류 등 26가지 오류 검출 확인 |
| `tests/all_insns.s` | CPU 명령 56개와 가상 명령을 한 번씩 쓴 인코딩 대조용 소스 |
| `tests/all_insns_gas.s` | 위 소스를 GNU as 와 배치가 같도록 고친 것. CPUlator 에서 Compile 해 바이트 단위로 비교 |
| [docs/동작_세부.md](docs/동작_세부.md) | 어셈블러가 무엇을 어떻게 처리하는지, PDF 범위 밖에서 더 지원하는 것 |
| [docs/검증.md](docs/검증.md) | 검증 과정과 결과, 작업 중 나온 문제와 수정 |
| [docs/프롬프트.md](docs/프롬프트.md) | 생성 · 검증에 쓴 프롬프트 |

## 검증 실행

```
python tests/test_pdf.py
python tests/test_errors.py
```
