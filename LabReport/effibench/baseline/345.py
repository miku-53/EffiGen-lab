# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def reverseVowels(self, s):
        vowels='aeiouAEIOU'
        values=[c for c in s if c in vowels]
        result=''
        for c in s:
            if c in vowels:
                c=values.pop()
            result=result+c
        return result
