"""Проверка фильтра 1 без n8n: прогоняет tests/filter_cases.json через код ноды. Нужен node.
Запуск: python3 tests/test_filter.py"""
import json, pathlib, subprocess, sys

ROOT = pathlib.Path(__file__).parents[1]
wf = json.loads((ROOT / 'workflows' / 'tg-parser.json').read_text())
code = next(n for n in wf['nodes'] if n['name'] == 'Фильтр 1: ключевые слова')['parameters']['jsCode']
cases = json.loads((ROOT / 'tests' / 'filter_cases.json').read_text())
texts = cases['lead'] + cases['no']
js = ('const $input={all:()=>' + json.dumps([{'json': {'body': {'text': t}}} for t in texts], ensure_ascii=False) +
      '};console.log(JSON.stringify((()=>{' + code + '})().map(o=>o.json.text)))')
passed = set(json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout))
miss = [t for t in cases['lead'] if t not in passed]
leak = [t for t in cases['no'] if t in passed]
for t in miss: print('ПРОПУЩЕН ЛИД:', t)
for t in leak: print('ЛИШНЕЕ:     ', t)
print(f"лиды {len(cases['lead']) - len(miss)}/{len(cases['lead'])}, мусор прошёл {len(leak)}/{len(cases['no'])}")
sys.exit(1 if miss else 0)
