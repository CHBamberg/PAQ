import re, sys, pathlib
root = pathlib.Path(sys.argv[1])
call = re.compile(r'->(query|exec|prepare)\(')
total = flagged = 0
for f in sorted(list(root.glob('public/**/*.php')) + list(root.glob('private/**/*.php')) + list(root.glob('private/*.php'))):
    s = f.read_text()
    for m in call.finditer(s):
        i = m.end(); depth = 1; q = None; j = i
        while j < len(s) and depth:
            c = s[j]
            if q:
                if c == '\\': j += 1
                elif c == q: q = None
            elif c in '\'"': q = c
            elif c == '(': depth += 1
            elif c == ')': depth -= 1
            j += 1
        arg = s[i:j-1]
        line = s.count('\n', 0, m.start()) + 1
        total += 1
        # remove single-quoted literals (no interpolation there); look for $var, concatenation or function calls in the rest
        stripped = re.sub(r"'(?:[^'\\]|\\.)*'", "''", arg)
        if re.search(r'\$|\.\s|\s\.|\(', stripped):
            flagged += 1
            print(f"{f.relative_to(root)}:{line}: {' '.join(arg.split())[:170]}")
print(f"\n{total} SQL calls, {flagged} with a variable, concatenation or function call inside the SQL text", file=sys.stderr)
