# Grounding Slice 1: mutation test report

Mutants run: 45; valid: 45; killed: 44; survived: 1; invalid patterns: 0.
Mutation score (killed / valid): 97.8%

| id | file | broken rule | result | first failing line |
|---|---|---|---|---|
| T01 | text.py | comparator "at least" no longer recognised | killed | 1 failed, 50 passed in 0.43s |
| T02 | text.py | comparator "not less than" removed | killed | 1 failed, 51 passed in 0.45s |
| T03 | text.py | impossible days (31 Feb) accepted | killed | 1 failed, 36 passed in 0.43s |
| T04 | text.py | dd/mm vs mm/dd ambiguity ignored | killed | 1 failed, 35 passed in 0.37s |
| T05 | text.py | invalid number words ('five six') accepted | killed | 1 failed, 15 passed in 0.44s |
| T06 | text.py | section/rule numbers treated as values | killed | 1 failed, 39 passed in 0.42s |
| T07 | text.py | currency symbol ignored (prefix form) | killed | 1 failed, 189 passed in 0.86s |
| T08 | text.py | duration unit ignored | killed | 1 failed, 34 passed in 0.38s |
| T09 | text.py | percent and bare number share one key | killed | 1 failed, 19 passed in 0.33s |
| T10 | text.py | wrapped lines treated as headings | killed | 1 failed, 4 passed in 0.33s |
| T11 | text.py | abbreviations end sentences | killed | 1 failed, 2 passed in 0.32s |
| T12 | text.py | phone/ID numbers treated as values | killed | 1 failed, 41 passed in 0.41s |
| F01 | facts.py | strong binding allowed over long gaps | killed | 1 failed, 129 passed in 0.74s |
| F02 | facts.py | coordinated rival heads ignored | killed | 1 failed, 127 passed in 0.72s |
| F03 | facts.py | 'respectively' ignored | killed | 1 failed, 128 passed in 0.59s |
| F04 | facts.py | instruction-like sentences become facts | killed | 1 failed, 122 passed in 0.61s |
| F05 | facts.py | table rows attached | killed | 1 failed, 122 passed in 0.57s |
| F06 | facts.py | value-type check removed | killed | 1 failed, 112 passed in 0.61s |
| F07 | facts.py | unit check removed | killed | 1 failed, 130 passed in 0.61s |
| F08 | facts.py | bound conflict check removed | killed | 1 failed, 114 passed in 0.63s |
| F09 | facts.py | values inside condition clauses accepted | killed | 1 failed, 115 passed in 0.58s |
| F10 | facts.py | loose binding allowed with several values | killed | 1 failed, 111 passed in 0.59s |
| F11 | facts.py | heads on both sides not detected | killed | 1 failed, 102 passed in 0.56s |
| F12 | facts.py | coordinated same-kind values not detected | killed | 1 failed, 104 passed in 0.53s |
| F13 | facts.py | negation never detected | killed | 1 failed, 118 passed in 0.65s |
| F14 | facts.py | scope qualifiers never recorded | killed | 1 failed, 119 passed in 0.59s |
| F15 | facts.py | 'only if' requirement clauses treated as conditions | killed | 1 failed, 117 passed in 0.62s |
| F16 | facts.py | ranges attached as scalar values | killed | 1 failed, 122 passed in 0.64s |
| F17 | facts.py | heading scope not carried | killed | 1 failed, 121 passed in 0.64s |
| L01 | lexicon.py | longest-phrase-wins removed | killed | 1 failed, 74 passed in 0.53s |
| L02 | lexicon.py | duplicate phrases across relations allowed | killed | 1 failed, 69 passed in 0.52s |
| L03 | lexicon.py | every scope phrase treated as recognised | killed | 1 failed, 80 passed in 0.64s |
| L04 | lexicon.py | head phrases need not be contiguous | killed | 1 failed, 76 passed in 0.59s |
| Q01 | question.py | question bound conflict ignored | killed | 1 failed, 92 passed in 0.67s |
| Q02 | question.py | ambiguity reported as plain unknown | killed | 1 failed, 91 passed in 0.55s |
| Q03 | question.py | question value-type conflict ignored | killed | 1 failed, 93 passed in 0.69s |
| M01 | match.py | relation id equality not required | killed | 1 failed, 131 passed in 0.75s |
| M02 | match.py | missing scope not detected | killed | 1 failed, 429 passed in 1.42s |
| M03 | match.py | narrower-scope facts accepted | killed | 1 failed, 140 passed in 0.67s |
| M04 | match.py | explicit-bound relations ignore bounds | killed | 1 failed, 141 passed in 0.72s |
| M05 | match.py | negated facts accepted | killed | 1 failed, 429 passed in 1.96s |
| M06 | match.py | conflicting values accepted | killed | 1 failed, 142 passed in 0.73s |
| M07 | match.py | unrecognised question scope ignored | killed | 1 failed, 137 passed in 0.70s |
| M08 | match.py | unknown question relation not refused | SURVIVED | 435 passed in 2.16s |
| M09 | match.py | unrecognised fact scope ignored | killed | 1 failed, 140 passed in 0.68s |

Notes: run 1 killed 39/45 (86.7%); the six survivors exposed missing tests (wrapped-line heading, strong-gap length,
coordinated rival heads, `respectively`, number units), which were added; run 2 killed 44/45. M08 is an **equivalent
mutant**: `unknown_relation` is also caught by the next guard (`not frame.resolved`), so removing the first check
cannot change behaviour. It is kept as a redundant defence.
