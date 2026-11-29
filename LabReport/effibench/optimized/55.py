# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def canJump(self, nums):
        farthest=0
        for i,step in enumerate(nums):
            if i>farthest:
                return False
            reach=i+step
            if reach>farthest:
                farthest=reach
            if farthest>=len(nums)-1:
                return True
        return True
