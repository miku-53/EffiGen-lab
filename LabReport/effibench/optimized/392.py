# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def isSubsequence(self, s, t):
        position=0
        for character in s:
            found=t.find(character,position)
            if found<0:
                return False
            position=found+1
        return True
