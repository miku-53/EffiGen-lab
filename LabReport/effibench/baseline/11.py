# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def maxArea(self, height):
        best = 0
        for i in range(len(height)):
            for j in range(i+1, len(height)):
                area = min(height[i], height[j]) * (j-i)
                best = max(best, area)
        return best
