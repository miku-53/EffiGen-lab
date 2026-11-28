# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def candy(self, ratings):
        candies=[1]*len(ratings)
        for i in range(1,len(ratings)):
            if ratings[i]>ratings[i-1]:
                candies[i]=candies[i-1]+1
        for i in range(len(ratings)-2,-1,-1):
            if ratings[i]>ratings[i+1] and candies[i]<=candies[i+1]:
                candies[i]=candies[i+1]+1
        return sum(candies)
