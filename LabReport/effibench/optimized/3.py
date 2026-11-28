# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def lengthOfLongestSubstring(self, s):
        last={}
        left=best=0
        for right,c in enumerate(s):
            left=max(left,last.get(c,-1)+1)
            last[c]=right
            length=right-left+1
            if length>best:
                best=length
        return best
