# 最小端到端复现（随交付入库）：两路独立守恒、逐行点名、矩阵漂移
# 用法：python scripts/e2e_min.py    正常退出码 0
# 输出 9 行：1 归一化两侧一致，2 残留检测两路一致，3 Luhn 正反例，
# 4 源行数与拆分新增，5 入库/错误/重复，6 守恒 54 对 54，
# 7 矩阵漂移 0，8 多方法行漏写一条被点名（54, 48, 6，点名 6 行），
# 9 再删一条并改月份后守恒 54/47/7、矩阵漂移 7

from types import SimpleNamespace as N

CREATE, UPDATE, UNCHANGED, ERROR, DUP = 0, 1, 2, 3, 4
PERSISTED = (CREATE, UPDATE, UNCHANGED)

def norm(raw):
    # 本块只传整数列表
    return [int(d) for d in raw]

def old_id(raw):
    # 15 位旧证：6 位地址 + YYMMDD + 3 位顺序，月日越界即不是证件
    ds = norm(raw)
    if len(ds) != 15:
        return 0
    mm = ds[6] * 10 + ds[7]
    dd = ds[8] * 10 + ds[9]
    if mm - 1 in range(12) and dd - 1 in range(31):
        return 1
    return 0

def luhn(raw):
    # 卡号 Luhn；只在卡号长度上调用
    ds = norm(raw)
    total = 0
    n = len(ds)
    for i in range(n):
        d = ds[n - 1 - i]
        if i % 2 == 1:
            d = d * 2
            if d // 10:
                d = d - 9
        total = total + d
    return total % 10 == 0

def is_mobile(ds):
    return len(ds) == 11 and ds[0] == 1 and ds[1] in (3, 4, 5, 6, 7, 8, 9)

def kind(raw):
    # 1 身份证 / 2 卡 / 3 手机 / 0 其它；18 位先按身份证命中，不进卡号分支
    ds = norm(raw)
    if len(ds) == 18:
        return 1
    if old_id(ds):
        return 1
    if is_mobile(ds):
        return 3
    if len(ds) in (15, 16, 17, 19) and luhn(ds):
        return 2
    return 0

def residual(raw):
    # 18 位只按身份证判，不进卡号集合
    ds = norm(raw)
    shaped = is_mobile(ds) or old_id(ds) or (len(ds) in (15, 16, 17, 19) and luhn(ds))
    return 1 if shaped else 0

# 源夹具 48 行：19 单方法新增、6 双方法新增、4 单方法更新、6 单方法未变、9 有方法的错误、1 缺方法的错误、3 单方法重复
spec = [
    N(rows=19, methods=1, outcome=CREATE),
    N(rows=6, methods=2, outcome=CREATE),
    N(rows=4, methods=1, outcome=UPDATE),
    N(rows=6, methods=1, outcome=UNCHANGED),
    N(rows=9, methods=1, outcome=ERROR),
    N(rows=1, methods=0, outcome=ERROR),
    N(rows=3, methods=1, outcome=DUP),
]
fixture = []
for group in spec:
    for n in range(group.rows):
        fixture.append(N(row_no=len(fixture) + 1, methods=group.methods,
                         outcome=group.outcome, month=n % 4 + 1))

# 导入器：与仓库 mapper 同口径，只写三类；skip_split=1 时故意漏写多方法行的最后一条
def import_rows(rows, skip_split=0):
    store = []
    for row in rows:
        if row.outcome not in PERSISTED:
            continue
        for m in range(1, row.methods + 1):
            if skip_split and m == row.methods and row.methods != 1:
                continue
            store.append(N(method=m, month=row.month, row_no=row.row_no))
    return store

store = import_rows(fixture)
broken = import_rows(fixture, skip_split=1)

# 校验器只读源夹具与 store，不复用导入器的任何计数
def sides(rows, store):
    c = {}
    for s in store:
        c[s.row_no] = c.get(s.row_no, 0) + 1
    pairs = []
    for row in rows:
        if row.outcome in PERSISTED:
            pairs.append((row.methods, c.get(row.row_no, 0)))
        else:
            pairs.append((1, 1))
    return sum(l for l, r in pairs), sum(r for l, r in pairs), sum(1 for l, r in pairs if l != r)

# 矩阵：源侧按入库行展开方法，库侧数 store 实写记录
def drift(rows, store):
    src = {}
    for row in rows:
        if row.outcome in PERSISTED:
            for m in range(1, row.methods + 1):
                key = (m, row.month)
                src[key] = src.get(key, 0) + 1
    db = {}
    for s in store:
        key = (s.method, s.month)
        db[key] = db.get(key, 0) + 1
    keys = list(src) + [k for k in db if k not in src]
    return sum(1 for k in keys if src.get(k, 0) != db.get(k, 0))

split_extra = sum(r.methods - 1 for r in fixture if r.outcome in PERSISTED)
errors = sum(1 for r in fixture if r.outcome == ERROR)
dups = sum(1 for r in fixture if r.outcome == DUP)

# PII 分类：六段样例依次是 18 位证、15 位旧证、Visa 测试卡、手机、业务号、14 位时间戳；期望值并排比较
pii = [[1] * 18, [1] * 15, [4] + [1] * 15, [1, 3] + [9] * 9, [1] * 14, [1] * 11]
want_kind = [1, 1, 2, 3, 0, 0]
want_res = [0, 1, 1, 1, 0, 0]
got_kind = [kind(d) for d in pii]
got_res = [residual(d) for d in pii]
print(1, got_kind, want_kind, got_kind == want_kind)
print(2, got_res, want_res, got_res == want_res)
assert got_kind == want_kind
assert got_res == want_res

bad_card = luhn([4] * 16)
good_card = luhn([4, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1])
print(3, bad_card, good_card)
assert (bad_card, good_card) == (False, True)

print(4, len(fixture), split_extra)
print(5, len(store), errors, dups)
print(6, sides(fixture, store))
print(7, drift(fixture, store))
assert len(fixture) + split_extra == len(store) + errors + dups
assert sides(fixture, store) == (54, 54, 0)

# 负向一：导入器漏写多方法行的最后一条，守恒逐行点名 6 行
print(8, len(broken), sides(fixture, broken))
assert sides(fixture, broken) == (54, 48, 6)

# 负向二：再删一条已写记录并改一格月份，守恒与矩阵都要报错
broken.pop()
broken[0].month = 9
print(9, sides(fixture, broken), drift(fixture, broken))
assert sides(fixture, broken) == (54, 47, 7)
assert drift(fixture, broken) == 7
