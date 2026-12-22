"""Normalize workflow display names without changing job IDs or execution."""
import json
import yaml


def rename_jobs(source, names):
    """Change only job names, preserving comments, commands and stable job IDs."""
    document = yaml.compose(source)
    jobs = next((value for key, value in document.value if key.value == 'jobs'), None)
    if jobs is None:
        raise ValueError('Workflow has no jobs mapping')
    nodes = {key.value: value for key, value in jobs.value}
    unknown = names.keys() - nodes.keys()
    if unknown:
        raise ValueError(f'Unknown workflow jobs: {sorted(unknown)}')
    edits = []
    for key, name in names.items():
        node = nodes[key]
        current = next(((k, v) for k, v in node.value if k.value == 'name'), None)
        line = ' ' * node.start_mark.column + 'name: ' + json.dumps(name, ensure_ascii=False) + '\n'
        if current:
            k, v = current
            if v.value == name:
                continue
            end = v.end_mark.line + (v.end_mark.column > 0)
            edits.append((k.start_mark.line, end, line))
        else:
            edits.append((node.start_mark.line, node.start_mark.line, line))
    lines = source.splitlines(keepends=True)
    for start, end, line in sorted(edits, reverse=True):
        lines[start:end] = [line]
    result = ''.join(lines)
    before, after = yaml.safe_load(source), yaml.safe_load(result)
    for value in (before, after):
        for job in value['jobs'].values():
            job.pop('name', None)
    if before != after:
        raise ValueError('Refusing a naming change that alters workflow execution')
    return result
