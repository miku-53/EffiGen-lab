# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def rob(self, nums):
        if len(nums)==1:
            return nums[0]
        def linear(start,end):
            previous=current=0
            for i in range(start,end):
                take=previous+nums[i]
                previous,current=current,(take if take>current else current)
            return current
        return max(linear(0,len(nums)-1),linear(1,len(nums)))
