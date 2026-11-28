# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def candy(self, ratings):
        left=[1]*len(ratings)
        right=[1]*len(ratings)
        for i in range(1,len(ratings)):
            if ratings[i]>ratings[i-1]:
                left[i]=left[i-1]+1
        for i in range(len(ratings)-2,-1,-1):
            if ratings[i]>ratings[i+1]:
                right[i]=right[i+1]+1
        return sum(max(a,b) for a,b in zip(left,right))
