# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def uniquePaths(self, m, n):
        from math import comb
        return comb(m+n-2,min(m-1,n-1))
