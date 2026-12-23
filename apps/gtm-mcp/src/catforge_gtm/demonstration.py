"""A proposed check derived from this SKU's evidence. No category-specific presets."""


def demonstration(benefit, criterion, *, scene=None, task=None, requirement=None, parameter=None):
    setting = f"在「{scene}」场景中" if scene else "用本款样机"
    operation = f"完成「{task}」" if task else f"演示「{benefit}」的实际使用过程"
    opening = f"先确认「{requirement}」。" if requirement else ""
    check = (f"核对「{parameter}」的标称值与实测条件。" if parameter else
             "记录适用条件和可观察的结果，不承诺未验证的效果。")
    return f"{opening}{setting}{operation}，按「{criterion}」逐项核验。{check}"
