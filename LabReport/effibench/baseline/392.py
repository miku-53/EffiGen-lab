# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def isSubsequence(self, s, t):
        for c in s:
            position=t.find(c)
            if position<0:
                return False
            t=t[position+1:]
        return True
