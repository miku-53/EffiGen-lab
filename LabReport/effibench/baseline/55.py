# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def canJump(self, nums):
        reachable = [False] * len(nums)
        reachable[0] = True
        for i in range(1, len(nums)):
            for j in range(i):
                if reachable[j] and j + nums[j] >= i:
                    reachable[i] = True
                    break
        return reachable[-1]
