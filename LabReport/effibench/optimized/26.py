# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def removeDuplicates(self, nums):
        write=0
        for value in nums:
            if write==0 or value!=nums[write-1]:
                nums[write]=value
                write+=1
        return write
