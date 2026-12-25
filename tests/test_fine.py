from experiments.saturation_search.fine import advance
t='TRACKING';o='OVERLOAD_CANDIDATE'
assert advance(100,200,150,t)==(150,200,170)
assert advance(100,200,150,o)==(100,150,130)
assert advance(150,200,170,o)==(150,170,None)
assert advance(100,150,130,t)==(130,150,None)
assert advance(100,150,130,o)==(100,130,110)
assert advance(170,200,190,t)==(190,200,None)
assert advance(100,200,150,'UNCERTAIN')[2] is None
print('fine decisions passed')
