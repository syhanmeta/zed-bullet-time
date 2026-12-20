"""One-to-one assignment for pose tracks and labelled evaluation frames."""


def assign(costs):
    """Match as many valid pairs as possible, then minimize total cost.

    Rows are new observations, columns are old tracks. Costs in [0,1] or None.
    Hungarian shortest augmenting path with one unmatched slot per row.
    """
    n = len(costs)
    if not n or not costs[0]:
        return {}
    m = len(costs[0])
    width = m+n
    u,v = [0.]*(n+1),[0.]*(width+1)
    owner = [0]*(width+1)
    prev = [0]*(width+1)
    for i in range(1,n+1):
        owner[0] = i
        col = 0
        best = [float("inf")]*(width+1)
        visited = set()
        while owner[col]:
            visited.add(col)
            row = owner[col]
            delta = float("inf")
            for j in range(1,width+1):
                if j in visited:
                    continue
                cost = costs[row-1][j-1] if j<=m else n+1
                if cost is not None:
                    reduced = cost-u[row]-v[j]
                    if reduced<best[j]:
                        best[j],prev[j] = reduced,col
                if best[j]<delta:
                    delta,target = best[j],j
            for j in visited:
                u[owner[j]] += delta
                v[j] -= delta
            for j in range(1,width+1):
                if j not in visited:
                    best[j] -= delta
            col = target
        while col:
            owner[col] = owner[prev[col]]
            col = prev[col]
    return {owner[j]-1:j-1 for j in range(1,m+1) if owner[j]}
