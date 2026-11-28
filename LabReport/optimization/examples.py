"""Hand-written candidates for the offline end-to-end smoke run."""

EXAMPLES = {
    "HumanEval/5": (
        """def intersperse(numbers, delimeter):
    result = []
    for number in numbers:
        result = result + [number, delimeter]
    return result[:-1]
""",
        """def intersperse(numbers, delimeter):
    result = [delimeter] * max(0, 2 * len(numbers) - 1)
    result[::2] = numbers
    return result
""",
    ),
    "HumanEval/22": (
        """def filter_integers(values):
    result = []
    for value in values:
        if type(value) is int:
            result.append(value)
    return result
""",
        """def filter_integers(values):
    return [value for value in values if type(value) is int]
""",
    ),
    "HumanEval/27": (
        """def flip_case(string):
    return ''.join(character.swapcase() for character in string)
""",
        """def flip_case(string):
    return string.swapcase()
""",
    ),
}


def demo_candidate(task_id, stage, prompt):
    # Both feedback arms receive the same fixture. This mode exercises the
    # pipeline without producing evidence about model behavior.
    baseline, optimized = EXAMPLES[task_id]
    return optimized if stage.startswith("rd1_") else baseline
