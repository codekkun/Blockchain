def targets(low, high, *, state, approved, config):
    if state != 'WAITING_FOR_APPROVAL' or approved is not True:
        raise PermissionError('Explicit approval required')
    if not 0 < low < high <= 300:
        raise ValueError('Invalid interval')
    return list(range(low+config['step'],high,config['step']))
