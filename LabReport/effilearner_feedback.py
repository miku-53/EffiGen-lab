"""Portable EffiLearner-style diagnostic feedback, standard library only.

cProfile is FUNCTION-level. sys.settrace provides approximate line attribution.
tracemalloc reports Python allocations, not RSS, MU, or the paper's TMU.
Always benchmark separately without instrumentation. This is not a sandbox.
"""
from __future__ import annotations
import cProfile
import io
import linecache
import pstats
import sys
import time
import tracemalloc
from collections import defaultdict
from copy import deepcopy
from typing import Any, Callable


def _trace_pass(function: Callable, args: tuple, filename: str, memory: bool):
    rows = defaultdict(lambda: {'seconds': 0.0, 'hits': 0, 'positive_net_bytes': 0, 'max_live_python_bytes': 0})
    states = {}
    previous_trace = sys.gettrace()
    if memory and tracemalloc.is_tracing():
        raise RuntimeError('Call with tracemalloc disabled so the existing tracing state is preserved.')
    if memory:
        tracemalloc.start()
    def tracer(frame, event, value):
        if frame.f_code.co_filename != filename:
            return None
        key = id(frame)
        now = time.perf_counter_ns()
        current = tracemalloc.get_traced_memory()[0] if memory else 0
        previous = states.get(key)
        if previous is not None:
            oldline, oldtime, oldmem = previous
            row = rows[oldline]
            row['seconds'] += (now - oldtime) / 1e9
            if memory:
                row['positive_net_bytes'] += max(0, current - oldmem)
                row['max_live_python_bytes'] = max(row['max_live_python_bytes'], current)
        if event == 'line':
            rows[frame.f_lineno]['hits'] += 1
            states[key] = (frame.f_lineno, time.perf_counter_ns(), tracemalloc.get_traced_memory()[0] if memory else 0)
        elif event == 'return':
            states.pop(key, None)
        elif event == 'exception':
            # The next event attributes time from the exception location.
            states.pop(key, None)
        return tracer
    callargs = deepcopy(args)
    try:
        sys.settrace(tracer)
        function(*callargs)
    finally:
        sys.settrace(previous_trace)
        peak = tracemalloc.get_traced_memory()[1] if memory else 0
        if memory:
            tracemalloc.stop()
    return rows, peak


def profile_callable(function: Callable, args=(), top_n: int = 3) -> dict[str, Any]:
    if top_n < 1:
        raise ValueError('top_n must be positive')
    filename = function.__code__.co_filename
    timed, _ = _trace_pass(function, tuple(args), filename, False)
    memory, peak = _trace_pass(function, tuple(args), filename, True)
    profiler = cProfile.Profile()
    callargs = deepcopy(tuple(args))
    profiler.runcall(function, *callargs)
    stream = io.StringIO()
    pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats('cumulative').print_stats(12)
    def row(line, values):
        return {'line': line, 'source': linecache.getline(filename, line).strip(), **values}
    return {
        'time_top': [row(k,v) for k,v in sorted(timed.items(), key=lambda kv: kv[1]['seconds'], reverse=True)[:top_n]],
        'memory_top': [row(k,v) for k,v in sorted(memory.items(), key=lambda kv: kv[1]['positive_net_bytes'], reverse=True)[:top_n]],
        'profile_peak_python_bytes': peak,
        'cprofile_function_report': stream.getvalue(),
        'limitations': 'Diagnostic only: tracing overhead, inclusive nested call attribution, per-line positive NET Python allocation estimate (not allocation volume or RSS). No sum of line times is a benchmark.',
    }


def render_feedback(result: dict) -> str:
    out=['EffiLearner-style execution feedback for the supplied representative input.',
         'Approximate TIME hotspots (untraced benchmark is reported separately):']
    for r in result['time_top']:
        out.append(f"  line {r['line']}: {r['seconds']:.6f} s, {r['hits']} hits | {r['source']}")
    out.append('Approximate MEMORY hotspots (positive net Python allocation between line events):')
    for r in result['memory_top']:
        out.append(f"  line {r['line']}: {r['positive_net_bytes']} bytes, {r['hits']} hits | {r['source']}")
    out.extend([result['limitations'], 'Function-level cProfile:',result['cprofile_function_report'],
                'Preserve the public method signature and behavior, including in-place mutations. Optimize the bottleneck and explain time/memory tradeoffs. Return the complete Solution class.'])
    return '\n'.join(out)


def line_feedback(code: str, entrypoint: str, args=(), *, top_n=3, return_profile=False):
    """Accept a function or Solution.method; args is the positional argument tuple."""
    from typing import List, Optional, Tuple, Dict, Set
    from math import inf
    from itertools import pairwise
    filename='<effilearner_candidate>'
    linecache.cache[filename]=(len(code),None,code.splitlines(keepends=True),filename)
    scope={'List':List,'Optional':Optional,'Tuple':Tuple,'Dict':Dict,'Set':Set,'inf':inf,'pairwise':pairwise}
    exec(compile(code,filename,'exec'),scope)
    function=getattr(scope['Solution'](),entrypoint) if 'Solution' in scope else scope[entrypoint]
    result=profile_callable(function, args, top_n)
    return result if return_profile else render_feedback(result)
