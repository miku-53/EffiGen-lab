# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def rob(self, nums):
        previous=current=0
        for value in nums:
            take=previous+value
            previous,current=current,(take if take>current else current)
        return current
