# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def minPathSum(self, grid):
        row=[float('inf')]*len(grid[0])
        row[0]=0
        for values in grid:
            for j,value in enumerate(values):
                if j and row[j-1]<row[j]:
                    row[j]=row[j-1]+value
                else:
                    row[j]+=value
        return row[-1]
