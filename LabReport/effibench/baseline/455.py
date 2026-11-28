# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def findContentChildren(self, g, s):
        g=sorted(g)
        available=sorted(s)
        count=0
        for need in g:
            for i,size in enumerate(available):
                if size>=need:
                    count+=1
                    available.pop(i)
                    break
        return count
