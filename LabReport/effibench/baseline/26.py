# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def removeDuplicates(self, nums):
        unique = []
        for x in nums:
            if x not in unique:
                unique.append(x)
        nums[:len(unique)] = unique
        return len(unique)
