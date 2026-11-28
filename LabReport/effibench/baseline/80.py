# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def removeDuplicates(self, nums):
        result=[]
        for x in nums:
            if result.count(x)<2:
                result.append(x)
        nums[:len(result)]=result
        return len(result)
