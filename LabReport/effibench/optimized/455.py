# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def findContentChildren(self, g, s):
        children=sorted(g)
        cookies=sorted(s)
        child=0
        for size in cookies:
            if child==len(children):
                break
            if size>=children[child]:
                child+=1
        return child
